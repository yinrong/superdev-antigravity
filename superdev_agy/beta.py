"""Beta delivery & zero-bother process self-evolution ledger (.superdev/beta.yml).

Enforces the two-track loop around every human beta round:
1. Pre-beta readiness: strict mode verifies contract checks, fresh green gate,
   fresh 100% PASS Review Council, 0 open testless UFBs, and no duplicate active send.
2. Send beta via Feishu (<=5 lines, <=150 chars) with an optional 1-line digest while
   persisting the full 3-part BetaDeliveryBrief in `.superdev/beta_briefs/<round>.md`:
   (1) Revised iteration first principles & automated checks
   (2) Concrete changes shipped
   (3) AI-caught & self-fixed new issues (honest 0 allowed when clean; never fabricate)
3. Human replies with feedback -> auto-creates linked Intake + UFB (`feedback_received`).
4. Dual-track requirement before re-release or Stop completion:
   - Track A: `ProcessReflection` analyzing human cost (read/action/reply/thinking),
     distilling or revising `.superdev/principles.yml` first-principles auto-checks,
     and upgrading the lightest effective layer (`test_or_gate` > `rule_or_checklist` >
     `workflow_or_node` > `new_role` > `external_only`) with verified `upgrade_ref`.
   - Track B: fix product defect, add non-backdoor regression test, re-pass gate + council.
5. Re-send beta -> repeat until human replies unambiguously approved (`approved`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from superdev_agy import events as ev
from superdev_agy.council import CouncilRegistry
from superdev_agy.evidence import load_gate_receipt, verify_evidence
from superdev_agy.feishu import (
    FeishuTransport,
    classify_reply,
    format_beta_message,
)
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.gate import GatePipeline
from superdev_agy.intake import IntakeLedger
from superdev_agy.ledger import atomic_write, load_plan, resolve_project_roots
from superdev_agy.principles import PrinciplesError, PrinciplesRegistry
from superdev_agy.research import KnowledgeBase
from superdev_agy.rules import RulesRegistry
from superdev_agy.ufb import UfbLedger

__all__ = [
    "BetaError",
    "VALID_BETA_STATUSES",
    "VALID_UPGRADE_KINDS",
    "VALID_HUMAN_COSTS",
    "FeedbackEntry",
    "ProcessReflection",
    "AiCaughtIssue",
    "BetaDeliveryBrief",
    "BetaRound",
    "BetaLedger",
    "verify_upgrade_ref",
    "render_delivery_brief_markdown",
]

VALID_BETA_STATUSES = (
    "awaiting_feedback",
    "feedback_received",
    "evolving",
    "superseded",
    "approved",
)

VALID_UPGRADE_KINDS = (
    "test_or_gate",
    "rule_or_checklist",
    "workflow_or_node",
    "new_role",
    "external_only",
)

VALID_HUMAN_COSTS = (
    "extra_read",
    "extra_action",
    "extra_reply",
    "extra_thinking",
)


class BetaError(Exception):
    """Beta workflow, reflection, or readiness gate error."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class FeedbackEntry:
    id: str
    text: str
    sender_id: str = "user"
    received_at: str = ""
    intake_id: str = ""
    ufb_id: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "FeedbackEntry":
        if not isinstance(raw, dict):
            raise BetaError(f"Feedback #{idx} must be a mapping")
        fid = str(raw.get("id") or "").strip()
        text = str(raw.get("text") or "").strip()
        if not fid or not text:
            raise BetaError(f"Feedback #{idx} requires id and text")
        return cls(
            id=fid,
            text=text,
            sender_id=str(raw.get("sender_id") or "user"),
            received_at=str(raw.get("received_at") or ""),
            intake_id=str(raw.get("intake_id") or ""),
            ufb_id=str(raw.get("ufb_id") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "sender_id": self.sender_id,
            "received_at": self.received_at,
            "intake_id": self.intake_id,
            "ufb_id": self.ufb_id,
        }


@dataclass
class ProcessReflection:
    feedback_id: str
    human_cost: str
    why_missed: str
    upgrade_kind: str
    upgrade_ref: str = ""
    justification: str = ""
    methodology_note: str = ""
    recorded_at: str = ""
    first_principle_id: str = ""
    first_principle_action: str = ""
    first_principle_summary: str = ""
    auto_check_added: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "ProcessReflection":
        if not isinstance(raw, dict):
            raise BetaError(f"Reflection #{idx} must be a mapping")
        fid = str(raw.get("feedback_id") or "").strip()
        hcost = str(raw.get("human_cost") or "").strip()
        why = str(raw.get("why_missed") or "").strip()
        ukind = str(raw.get("upgrade_kind") or "").strip()
        if not fid or not why:
            raise BetaError(f"Reflection #{idx} requires feedback_id and why_missed")
        if hcost not in VALID_HUMAN_COSTS:
            raise BetaError(f"Reflection {fid} invalid human_cost {hcost!r}")
        if ukind not in VALID_UPGRADE_KINDS:
            raise BetaError(f"Reflection {fid} invalid upgrade_kind {ukind!r}")
        return cls(
            feedback_id=fid,
            human_cost=hcost,
            why_missed=why,
            upgrade_kind=ukind,
            upgrade_ref=str(raw.get("upgrade_ref") or ""),
            justification=str(raw.get("justification") or ""),
            methodology_note=str(raw.get("methodology_note") or ""),
            recorded_at=str(raw.get("recorded_at") or ""),
            first_principle_id=str(raw.get("first_principle_id") or ""),
            first_principle_action=str(raw.get("first_principle_action") or ""),
            first_principle_summary=str(raw.get("first_principle_summary") or ""),
            auto_check_added=str(raw.get("auto_check_added") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "feedback_id": self.feedback_id,
            "human_cost": self.human_cost,
            "why_missed": self.why_missed,
            "upgrade_kind": self.upgrade_kind,
            "upgrade_ref": self.upgrade_ref,
            "justification": self.justification,
            "methodology_note": self.methodology_note,
            "recorded_at": self.recorded_at,
            "first_principle_id": self.first_principle_id,
            "first_principle_action": self.first_principle_action,
            "first_principle_summary": self.first_principle_summary,
            "auto_check_added": self.auto_check_added,
        }


@dataclass
class AiCaughtIssue:
    """One issue caught and resolved by AI automated checks prior to human beta."""

    id: str
    title: str
    caught_by: str
    fix_summary: str
    fix_ref: str = ""
    principle_id: str = ""
    recorded_at: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "AiCaughtIssue":
        if not isinstance(raw, dict):
            raise BetaError(f"AI-caught issue #{idx} must be a mapping")
        aid = str(raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        caught_by = str(raw.get("caught_by") or "").strip()
        fix_summary = str(raw.get("fix_summary") or "").strip()
        if not aid or not title or not caught_by or not fix_summary:
            raise BetaError(
                f"AI-caught issue #{idx} requires non-empty id, title, caught_by, and fix_summary"
            )
        return cls(
            id=aid,
            title=title,
            caught_by=caught_by,
            fix_summary=fix_summary,
            fix_ref=str(raw.get("fix_ref") or ""),
            principle_id=str(raw.get("principle_id") or ""),
            recorded_at=str(raw.get("recorded_at") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "caught_by": self.caught_by,
            "fix_summary": self.fix_summary,
            "fix_ref": self.fix_ref,
            "principle_id": self.principle_id,
            "recorded_at": self.recorded_at,
        }


@dataclass
class BetaDeliveryBrief:
    """3-part delivery summary bound to a beta round."""

    revised_principles: list[dict[str, Any]] = field(default_factory=list)
    changes: list[str] = field(default_factory=list)
    ai_caught_issues: list[AiCaughtIssue] = field(default_factory=list)
    auto_checks_run: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: Any) -> "BetaDeliveryBrief":
        if not isinstance(raw, dict):
            raise BetaError("delivery_brief must be a mapping")
        rp = [dict(x) for x in (raw.get("revised_principles") or []) if isinstance(x, dict)]
        changes = [str(c) for c in (raw.get("changes") or []) if str(c).strip()]
        ai_issues = [
            AiCaughtIssue.from_dict(x, i)
            for i, x in enumerate(raw.get("ai_caught_issues") or [], 1)
        ]
        checks = [str(c) for c in (raw.get("auto_checks_run") or []) if str(c).strip()]
        return cls(
            revised_principles=rp,
            changes=changes,
            ai_caught_issues=ai_issues,
            auto_checks_run=checks,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "revised_principles": [dict(x) for x in self.revised_principles],
            "changes": list(self.changes),
            "ai_caught_issues": [x.to_dict() for x in self.ai_caught_issues],
            "auto_checks_run": list(self.auto_checks_run),
        }


@dataclass
class BetaRound:
    id: str
    iteration: str
    version: str
    summary: str
    status: str = "awaiting_feedback"
    preview_url: str = ""
    tree_fingerprint: str = ""
    message_text: str = ""
    message_id: str = ""
    chat_id: str = ""
    sent_create_time_ms: int = 0
    sent_at: str = ""
    feedbacks: list[FeedbackEntry] = field(default_factory=list)
    reflections: list[ProcessReflection] = field(default_factory=list)
    linked_ufb_ids: list[str] = field(default_factory=list)
    approval_text: str = ""
    approved_at: str = ""
    delivery_brief: BetaDeliveryBrief | None = None
    brief_path: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "BetaRound":
        if not isinstance(raw, dict):
            raise BetaError(f"Beta round #{idx} must be a mapping")
        rid = str(raw.get("id") or "").strip()
        iteration = str(raw.get("iteration") or "").strip()
        version = str(raw.get("version") or "").strip()
        summary = str(raw.get("summary") or "").strip()
        if not rid or not iteration or not version:
            raise BetaError(f"Beta round #{idx} requires id, iteration, and version")
        status = str(raw.get("status") or "awaiting_feedback").strip()
        if status not in VALID_BETA_STATUSES:
            raise BetaError(f"Beta round {rid} invalid status {status!r}")
        raw_brief = raw.get("delivery_brief")
        brief = BetaDeliveryBrief.from_dict(raw_brief) if isinstance(raw_brief, dict) else None
        return cls(
            id=rid,
            iteration=iteration,
            version=version,
            summary=summary,
            status=status,
            preview_url=str(raw.get("preview_url") or ""),
            tree_fingerprint=str(raw.get("tree_fingerprint") or ""),
            message_text=str(raw.get("message_text") or ""),
            message_id=str(raw.get("message_id") or ""),
            chat_id=str(raw.get("chat_id") or ""),
            sent_create_time_ms=int(raw.get("sent_create_time_ms") or 0),
            sent_at=str(raw.get("sent_at") or ""),
            feedbacks=[
                FeedbackEntry.from_dict(f, i) for i, f in enumerate(raw.get("feedbacks") or [], 1)
            ],
            reflections=[
                ProcessReflection.from_dict(r, i) for i, r in enumerate(raw.get("reflections") or [], 1)
            ],
            linked_ufb_ids=[str(u) for u in (raw.get("linked_ufb_ids") or [])],
            approval_text=str(raw.get("approval_text") or ""),
            approved_at=str(raw.get("approved_at") or ""),
            delivery_brief=brief,
            brief_path=str(raw.get("brief_path") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "iteration": self.iteration,
            "version": self.version,
            "summary": self.summary,
            "status": self.status,
            "preview_url": self.preview_url,
            "tree_fingerprint": self.tree_fingerprint,
            "message_text": self.message_text,
            "message_id": self.message_id,
            "chat_id": self.chat_id,
            "sent_create_time_ms": self.sent_create_time_ms,
            "sent_at": self.sent_at,
            "feedbacks": [f.to_dict() for f in self.feedbacks],
            "reflections": [r.to_dict() for r in self.reflections],
            "linked_ufb_ids": list(self.linked_ufb_ids),
            "approval_text": self.approval_text,
            "approved_at": self.approved_at,
            "delivery_brief": self.delivery_brief.to_dict() if self.delivery_brief else None,
            "brief_path": self.brief_path,
        }

    def unreflected_feedback_ids(self) -> list[str]:
        covered = {r.feedback_id for r in self.reflections}
        return [f.id for f in self.feedbacks if f.id not in covered]


def verify_upgrade_ref(
    repo_root: str | Path,
    upgrade_kind: str,
    upgrade_ref: str,
    justification: str = "",
) -> None:
    """Verify that a ProcessReflection or Principle points to a real persisted artifact."""
    if upgrade_kind not in VALID_UPGRADE_KINDS:
        raise BetaError(f"Invalid upgrade_kind {upgrade_kind!r}; expected {VALID_UPGRADE_KINDS}")

    if upgrade_kind == "new_role" and not (justification or "").strip():
        raise BetaError(
            "upgrade_kind='new_role' requires justification explaining why existing roles/tests/rules were insufficient"
        )
    if upgrade_kind == "external_only":
        if not (justification or "").strip():
            raise BetaError("upgrade_kind='external_only' requires explicit justification")
        return

    ref = (upgrade_ref or "").strip()
    if not ref:
        raise BetaError(
            f"upgrade_kind={upgrade_kind!r} requires a concrete upgrade_ref (e.g. test:<path>, rule:<id>, council:<id>, gate:<step>)"
        )

    root, sd_dir = resolve_project_roots(repo_root)
    if ref.startswith(("test:", "workflow:", "file:")):
        rel = ref.split(":", 1)[1].strip()
        target = root / rel
        if not rel or not target.is_file():
            raise BetaError(f"Referenced artifact does not exist on disk: {ref}")
        return

    if ref.startswith("council:"):
        rid = ref.split(":", 1)[1].strip()
        roles = CouncilRegistry(sd_dir).load_roles()
        if not any(r.id == rid for r in roles):
            raise BetaError(f"Referenced council role not registered in .superdev/council.yml: {rid}")
        return

    if ref.startswith("rule:"):
        rid = ref.split(":", 1)[1].strip()
        rules = RulesRegistry(sd_dir / "rules.yml").load()
        if not any(r.id == rid for r in rules):
            raise BetaError(f"Referenced rule not registered in .superdev/rules.yml: {rid}")
        return

    if ref.startswith("kb:"):
        pat = ref.split(":", 1)[1].strip()
        kb = KnowledgeBase(sd_dir / "kb.yml")
        all_pats = [e.get("pattern", "") for e in kb.entries("pitfall") + kb.entries("worked")]
        if pat not in all_pats:
            raise BetaError(f"Referenced knowledge-base pattern not found in .superdev/kb.yml: {pat}")
        return

    if ref.startswith("gate:"):
        step_name = ref.split(":", 1)[1].strip()
        pipe = GatePipeline.from_config(root)
        if not any(s.name == step_name for s in pipe.steps):
            raise BetaError(f"Referenced gate step not found in gate.yml: {step_name}")
        return

    if not (root / ref).is_file():
        raise BetaError(f"Referenced upgrade_ref file not found: {ref}")


def render_delivery_brief_markdown(rnd: BetaRound) -> str:
    """Render the readable 3-part delivery brief for a BetaRound."""
    brief = rnd.delivery_brief or BetaDeliveryBrief(changes=[rnd.summary] if rnd.summary else [])
    fp_short = rnd.tree_fingerprint[:12] if rnd.tree_fingerprint else "-"
    lines = [
        f"# 内测交付简报：{rnd.id} ({rnd.version})",
        "",
        f"- 迭代：`{rnd.iteration}` | 指纹：`{fp_short}` | 状态：`{rnd.status}`",
        "",
        "## 1. 本次修订的项目迭代第一性原理",
        "",
    ]
    if brief.revised_principles:
        for rp in brief.revised_principles:
            pid = rp.get("id", "-")
            action = rp.get("action", "revised")
            rev = rp.get("revision", 1)
            title = rp.get("title", "")
            axiom = rp.get("axiom", "")
            auto_chk = rp.get("auto_check", "")
            chk_ref = rp.get("check_ref", "")
            reason = str(rp.get("reason") or "").strip()
            line = f"- **[{pid} {action} rev.{rev}] {title}**: {axiom}"
            if auto_chk:
                line += f" | 自动检查: {auto_chk}"
            if chk_ref:
                line += f" (`{chk_ref}`)"
            if reason:
                line += f" [来源: {reason}]"
            lines.append(line)
    else:
        lines.append("- 本轮未修订第一性原理（初版基线或沿用既有第一性原理）。")

    lines.extend(["", "## 2. 本次具体改动", ""])
    if brief.changes:
        for ch in brief.changes:
            lines.append(f"- {ch}")
    else:
        lines.append(f"- {rnd.summary or '无'}")

    lines.extend(["", "## 3. AI 自动发现并解决的新问题", ""])
    if brief.ai_caught_issues:
        for ai in brief.ai_caught_issues:
            line = f"- **[{ai.id}] {ai.title}** | 检出机制: {ai.caught_by} | 修复方案: {ai.fix_summary}"
            if ai.principle_id:
                line += f" | 关联原理: `{ai.principle_id}`"
            if ai.fix_ref:
                line += f" (`{ai.fix_ref}`)"
            lines.append(line)
    else:
        ran = ", ".join(brief.auto_checks_run) if brief.auto_checks_run else "无"
        lines.append(f"- 本次自动检查未发现新问题（已执行自动检查：{ran}）。")

    if brief.auto_checks_run and brief.ai_caught_issues:
        lines.extend(["", f"> 已执行自动检查：{', '.join(brief.auto_checks_run)}"])
    lines.append("")
    return "\n".join(lines)


class BetaLedger:
    """Manages .superdev/beta.yml, pending AI-caught issues, and 3-part briefs."""

    def __init__(self, superdev_dir: str | Path):
        self.superdev_dir = Path(superdev_dir)
        self.path = self.superdev_dir / "beta.yml"

    def _load_raw(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"rounds": [], "pending_ai_caught": []}
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise BetaError(f"Invalid YAML in {self.path}: {e}") from e
        if raw is None:
            return {"rounds": [], "pending_ai_caught": []}
        if not isinstance(raw, dict):
            raise BetaError(f"beta.yml must be a mapping: {self.path}")
        return raw

    def load(self) -> list[BetaRound]:
        raw = self._load_raw()
        rounds_raw = raw.get("rounds") or []
        if not isinstance(rounds_raw, list):
            raise BetaError("beta.yml 'rounds' must be a list")
        rounds = [BetaRound.from_dict(r, i) for i, r in enumerate(rounds_raw, 1)]
        seen: set[str] = set()
        for r in rounds:
            if r.id in seen:
                raise BetaError(f"Duplicate beta round id: {r.id}")
            seen.add(r.id)
        return rounds

    def load_pending_ai_caught(self) -> list[AiCaughtIssue]:
        raw = self._load_raw()
        pending_raw = raw.get("pending_ai_caught") or []
        if not isinstance(pending_raw, list):
            raise BetaError("beta.yml 'pending_ai_caught' must be a list")
        return [AiCaughtIssue.from_dict(x, i) for i, x in enumerate(pending_raw, 1)]

    def save_all(
        self,
        rounds: list[BetaRound],
        pending_ai_caught: list[AiCaughtIssue] | None = None,
    ) -> None:
        pending = (
            self.load_pending_ai_caught()
            if pending_ai_caught is None
            else list(pending_ai_caught)
        )
        data: dict[str, Any] = {
            "rounds": [r.to_dict() for r in rounds],
            "pending_ai_caught": [x.to_dict() for x in pending],
        }
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.path, text)

    def save(self, rounds: list[BetaRound]) -> None:
        self.save_all(rounds, pending_ai_caught=None)

    def latest_round(self) -> BetaRound | None:
        rounds = self.load()
        return rounds[-1] if rounds else None

    def get_round(self, round_id: str) -> BetaRound:
        for r in self.load():
            if r.id == round_id:
                return r
        raise BetaError(f"Beta round '{round_id}' not found")

    def _next_round_id(self, rounds: list[BetaRound]) -> str:
        max_n = 0
        for r in rounds:
            if r.id.startswith("BETA-R") and r.id[6:].isdigit():
                max_n = max(max_n, int(r.id[6:]))
        return f"BETA-R{max_n + 1:02d}"

    def _next_ai_id(
        self, rounds: list[BetaRound], pending: list[AiCaughtIssue], extra: int = 0
    ) -> str:
        max_n = 0
        all_items: list[AiCaughtIssue] = list(pending)
        for r in rounds:
            if r.delivery_brief is not None:
                all_items.extend(r.delivery_brief.ai_caught_issues)
        for item in all_items:
            if item.id.startswith("AI-") and item.id[3:].isdigit():
                max_n = max(max_n, int(item.id[3:]))
        return f"AI-{max_n + 1 + extra:02d}"

    def record_ai_caught(
        self,
        repo_root: str | Path,
        *,
        title: str,
        caught_by: str,
        fix_summary: str,
        fix_ref: str = "",
        principle_id: str = "",
        event_log: ev.EventLog | None = None,
    ) -> AiCaughtIssue:
        """Record an issue proactively caught & fixed by automated AI verification."""
        root, sd_dir = resolve_project_roots(repo_root)
        c_title = (title or "").strip()
        c_by = (caught_by or "").strip()
        c_fix = (fix_summary or "").strip()
        c_ref = (fix_ref or "").strip()
        c_pid = (principle_id or "").strip()
        if not c_title or not c_by or not c_fix:
            raise BetaError("title, caught_by, and fix_summary must all be non-empty")
        if c_ref:
            verify_upgrade_ref(root, "test_or_gate", c_ref)
        if c_pid and PrinciplesRegistry(sd_dir / "principles.yml").get(c_pid) is None:
            raise BetaError(f"Referenced principle_id not found in .superdev/principles.yml: {c_pid}")

        rounds = self.load()
        pending = self.load_pending_ai_caught()
        issue = AiCaughtIssue(
            id=self._next_ai_id(rounds, pending),
            title=c_title,
            caught_by=c_by,
            fix_summary=c_fix,
            fix_ref=c_ref,
            principle_id=c_pid,
            recorded_at=_now(),
        )
        pending.append(issue)
        self.save_all(rounds, pending)
        if event_log is not None:
            event_log.append(
                ev.AI_ISSUE_CAUGHT,
                {
                    "issue_id": issue.id,
                    "title": issue.title,
                    "caught_by": issue.caught_by,
                    "fix_ref": issue.fix_ref,
                    "principle_id": issue.principle_id,
                },
            )
        return issue

    def check_pre_beta_readiness(self, repo_root: str | Path) -> list[str]:
        root, sd_dir = resolve_project_roots(repo_root)
        issues: list[str] = []
        rounds = self.load()
        latest = rounds[-1] if rounds else None
        if latest is not None:
            if latest.status == "awaiting_feedback":
                issues.append(
                    f"Beta round {latest.id} ({latest.version}) is already awaiting_feedback; wait for reply before re-sending"
                )
            elif latest.status == "feedback_received":
                missing = latest.unreflected_feedback_ids()
                issues.append(
                    f"Previous beta round {latest.id} still has unreflected feedback ({', '.join(missing)}); run Track A reflection first"
                )

        plan = load_plan(sd_dir / "plan.yml")
        if plan.mode == "strict":
            from superdev_agy.check import check_project

            for p in check_project(root):
                issues.append(f"Contract check: {p}")
            open_ufbs = UfbLedger(sd_dir / "ufb.yml").open_without_test(root)
            if open_ufbs:
                issues.append(
                    "Open UFBs missing non-backdoor test_ref: " + ", ".join(u.id for u in open_ufbs)
                )
            if GatePipeline.config_exists(root):
                ok_gate, gate_msg = verify_evidence(root)
                if not ok_gate:
                    issues.append(f"Quality gate: {gate_msg}")
            cst = CouncilRegistry(sd_dir).evaluate_freshness(root)
            if not cst.ok:
                issues.append(f"Permanent Review Council: {cst.reason}")
        return issues

    def _discover_auto_checks(
        self,
        root: Path,
        sd_dir: Path,
        fp: str,
        explicit: list[str] | None,
    ) -> list[str]:
        checks: list[str] = [str(c).strip() for c in (explicit or []) if str(c).strip()]
        receipt = load_gate_receipt(sd_dir)
        if receipt is not None and receipt.green and receipt.tree_fingerprint == fp:
            for step_name in receipt.steps_run:
                if str(step_name).strip():
                    checks.append(f"gate:{step_name}")
        reg = CouncilRegistry(sd_dir)
        cst = reg.evaluate_freshness(root)
        latest = reg.load_latest_run() if cst.ok else None
        if isinstance(latest, dict):
            verdicts_raw = latest.get("verdicts") or {}
            items = verdicts_raw.values() if isinstance(verdicts_raw, dict) else verdicts_raw
            for v in items:
                if isinstance(v, dict) and v.get("role_id") and str(v.get("verdict", "")).upper() == "PASS":
                    checks.append(f"council:{v['role_id']}")
        for p in PrinciplesRegistry(sd_dir / "principles.yml").load():
            checks.append(f"{p.id}:{p.check_ref}")
        seen: set[str] = set()
        deduped: list[str] = []
        for c in checks:
            if c not in seen:
                seen.add(c)
                deduped.append(c)
        return deduped

    def _collect_revised_principles(
        self,
        sd_dir: Path,
        rounds: list[BetaRound],
        explicit_ids: list[str] | None,
    ) -> list[dict[str, Any]]:
        preg = PrinciplesRegistry(sd_dir / "principles.yml")
        evolving_rounds = [r for r in rounds if r.status == "evolving"]
        evolving_ids = {r.id for r in evolving_rounds}
        collected: list[dict[str, Any]] = []
        seen_ids: set[str] = set()

        for item in preg.revisions_for_rounds(evolving_ids):
            pid = str(item.get("id") or "")
            if pid and pid not in seen_ids:
                seen_ids.add(pid)
                collected.append(item)

        for r in evolving_rounds:
            for refl in r.reflections:
                pid = refl.first_principle_id.strip()
                if not pid or pid in seen_ids:
                    continue
                fp = preg.get(pid)
                if fp is not None:
                    seen_ids.add(pid)
                    collected.append({
                        "id": fp.id,
                        "title": fp.title,
                        "action": refl.first_principle_action or "reinforced",
                        "revision": fp.revision,
                        "axiom": fp.axiom,
                        "auto_check": fp.auto_check,
                        "check_ref": fp.check_ref,
                        "reason": refl.why_missed,
                    })

        for raw_pid in explicit_ids or []:
            pid = str(raw_pid).strip()
            if not pid or pid in seen_ids:
                continue
            fp = preg.get(pid)
            if fp is None:
                raise BetaError(f"Revised principle '{pid}' not found in .superdev/principles.yml")
            seen_ids.add(pid)
            latest_hist = fp.history[-1] if fp.history else {}
            collected.append({
                "id": fp.id,
                "title": fp.title,
                "action": str(latest_hist.get("action") or "revised"),
                "revision": fp.revision,
                "axiom": fp.axiom,
                "auto_check": fp.auto_check,
                "check_ref": fp.check_ref,
                "reason": str(latest_hist.get("reason") or ""),
            })
        return collected

    def send_beta(
        self,
        repo_root: str | Path,
        *,
        iteration: str,
        version: str,
        summary: str,
        preview_url: str = "",
        transport: FeishuTransport | None = None,
        dry_run: bool = False,
        to: str | None = None,
        id_type: str | None = None,
        changes: list[str] | None = None,
        ai_caught: list[dict[str, Any] | AiCaughtIssue] | None = None,
        auto_checks_run: list[str] | None = None,
        revised_principle_ids: list[str] | None = None,
        event_log: ev.EventLog | None = None,
    ) -> tuple[BetaRound, str]:
        root, sd_dir = resolve_project_roots(repo_root)
        issues = self.check_pre_beta_readiness(root)
        if issues:
            raise BetaError("Pre-beta readiness check failed:\n- " + "\n- ".join(issues))

        rounds = self.load()
        pending_ai = self.load_pending_ai_caught()
        new_id = self._next_round_id(rounds)
        fp = compute_tree_fingerprint(root)

        revised_principles = self._collect_revised_principles(sd_dir, rounds, revised_principle_ids)
        changes_list = [str(c).strip() for c in (changes or []) if str(c).strip()]
        if not changes_list and summary.strip():
            changes_list = [summary.strip()]

        ai_list: list[AiCaughtIssue] = list(pending_ai)
        for idx, raw_ai in enumerate(ai_caught or []):
            if isinstance(raw_ai, AiCaughtIssue):
                item = raw_ai
            elif isinstance(raw_ai, dict):
                obj = dict(raw_ai)
                if not str(obj.get("id") or "").strip():
                    obj["id"] = self._next_ai_id(rounds, pending_ai, extra=idx)
                if not obj.get("recorded_at"):
                    obj["recorded_at"] = _now()
                item = AiCaughtIssue.from_dict(obj, idx + 1)
            else:
                raise BetaError("ai_caught items must be mappings or AiCaughtIssue instances")
            if item.fix_ref:
                verify_upgrade_ref(root, "test_or_gate", item.fix_ref)
            ai_list.append(item)

        checks_list = self._discover_auto_checks(root, sd_dir, fp, auto_checks_run)
        brief = BetaDeliveryBrief(
            revised_principles=revised_principles,
            changes=changes_list,
            ai_caught_issues=ai_list,
            auto_checks_run=checks_list,
        )

        digest = ""
        if revised_principles or ai_list or (changes is not None and len(changes_list) > 0):
            digest = f"原理{len(revised_principles)}/改动{len(changes_list)}/AI自查修{len(ai_list)}"

        msg = format_beta_message(version, summary, preview_url=preview_url, brief_digest=digest)

        if dry_run:
            msg_id = "dry-run"
            chat_id = ""
            ct_ms = 0
        else:
            if transport is None:
                raise BetaError("Feishu transport required unless dry_run=True")
            sent = transport.send_text(msg, to=to, id_type=id_type)
            msg_id = sent.message_id
            chat_id = sent.chat_id
            ct_ms = sent.create_time_ms

        for prev in rounds:
            if prev.status == "evolving":
                prev.status = "superseded"

        rel_brief_path = f".superdev/beta_briefs/{new_id}.md"
        new_round = BetaRound(
            id=new_id,
            iteration=iteration.strip(),
            version=version.strip(),
            summary=summary.strip(),
            status="awaiting_feedback",
            preview_url=preview_url.strip(),
            tree_fingerprint=fp,
            message_text=msg,
            message_id=msg_id,
            chat_id=chat_id,
            sent_create_time_ms=ct_ms,
            sent_at=_now(),
            delivery_brief=brief,
            brief_path=rel_brief_path,
        )
        rounds.append(new_round)
        self.save_all(rounds, pending_ai_caught=[])

        brief_file = root / rel_brief_path
        atomic_write(brief_file, render_delivery_brief_markdown(new_round))

        if event_log is not None:
            event_log.append(
                ev.BETA_SENT,
                {
                    "round_id": new_round.id,
                    "iteration": new_round.iteration,
                    "version": new_round.version,
                    "fingerprint": fp,
                    "dry_run": dry_run,
                    "brief_path": rel_brief_path,
                    "revised_principles_count": len(revised_principles),
                    "ai_caught_count": len(ai_list),
                },
            )
        return new_round, msg

    def render_delivery_brief(self, round_id: str | None = None) -> str:
        rounds = self.load()
        if not rounds:
            raise BetaError("No beta rounds exist yet")
        target = rounds[-1] if not round_id else next((r for r in rounds if r.id == round_id), None)
        if target is None:
            raise BetaError(f"Beta round '{round_id}' not found")
        return render_delivery_brief_markdown(target)

    def receive_reply(
        self,
        repo_root: str | Path,
        text: str,
        *,
        sender_id: str = "user",
        round_id: str | None = None,
        auto_capture: bool = True,
        auto_ufb: bool = True,
        event_log: ev.EventLog | None = None,
    ) -> tuple[BetaRound, str]:
        root, sd_dir = resolve_project_roots(repo_root)
        rounds = self.load()
        if not rounds:
            raise BetaError("No beta rounds exist yet")
        target: BetaRound | None = None
        if round_id:
            for r in rounds:
                if r.id == round_id:
                    target = r
                    break
        else:
            target = rounds[-1]
        if target is None:
            raise BetaError(f"Beta round '{round_id}' not found")
        if target.status == "approved":
            raise BetaError(f"Beta round {target.id} is already approved")

        cleaned = (text or "").strip()
        if not cleaned:
            raise BetaError("Reply text cannot be empty")

        verdict = classify_reply(cleaned)
        if verdict == "approved":
            target.status = "approved"
            target.approval_text = cleaned
            target.approved_at = _now()
            self.save(rounds)
            if event_log is not None:
                event_log.append(
                    ev.BETA_APPROVED,
                    {"round_id": target.id, "version": target.version, "text": cleaned},
                )
            return target, "approved"

        fb_num = len(target.feedbacks) + 1
        fb_id = f"FB-{fb_num:02d}"
        intake_id = ""
        ufb_id = ""

        if auto_capture:
            intake = IntakeLedger(sd_dir / "intake.yml")
            in_item = intake.capture(cleaned, source=f"feishu-beta:{target.id}", event_log=event_log)
            intake_id = in_item.id
            if auto_ufb:
                title = cleaned.splitlines()[0][:80]
                embedded = intake.classify_and_embed(
                    in_item.id,
                    "ufb",
                    {"title": title, "repro_steps": cleaned},
                    root,
                    event_log=event_log,
                )
                ufb_id = embedded.embedded_ref.split(":", 1)[1] if ":" in embedded.embedded_ref else ""
        elif auto_ufb:
            u_item = UfbLedger(sd_dir / "ufb.yml").add(
                cleaned.splitlines()[0][:80],
                repro_steps=cleaned,
                source=f"feishu-beta:{target.id}",
                event_log=event_log,
            )
            ufb_id = u_item.id

        entry = FeedbackEntry(
            id=fb_id,
            text=cleaned,
            sender_id=sender_id,
            received_at=_now(),
            intake_id=intake_id,
            ufb_id=ufb_id,
        )
        target.feedbacks.append(entry)
        if ufb_id and ufb_id not in target.linked_ufb_ids:
            target.linked_ufb_ids.append(ufb_id)
        target.status = "feedback_received"
        self.save(rounds)

        if event_log is not None:
            event_log.append(
                ev.BETA_FEEDBACK_RECEIVED,
                {
                    "round_id": target.id,
                    "feedback_id": fb_id,
                    "intake_id": intake_id,
                    "ufb_id": ufb_id,
                },
            )
        return target, "feedback"

    def poll_feishu(
        self,
        repo_root: str | Path,
        transport: FeishuTransport,
        *,
        round_id: str | None = None,
        event_log: ev.EventLog | None = None,
    ) -> tuple[BetaRound, str | None]:
        rounds = self.load()
        if not rounds:
            raise BetaError("No beta rounds exist yet")
        target = rounds[-1] if not round_id else next((r for r in rounds if r.id == round_id), None)
        if target is None:
            raise BetaError(f"Beta round '{round_id}' not found")
        if target.status != "awaiting_feedback":
            return target, None
        replies = transport.fetch_replies(target.chat_id, since_ms=target.sent_create_time_ms)
        if not replies:
            return target, None

        combined_text = "\n".join(m.text for m in replies if m.text).strip()
        if not combined_text:
            return target, None
        updated, outcome = self.receive_reply(
            repo_root,
            combined_text,
            sender_id=replies[-1].sender_id,
            round_id=target.id,
            event_log=event_log,
        )
        return updated, outcome

    def record_reflection(
        self,
        repo_root: str | Path,
        round_id: str | None = None,
        *,
        feedback_id: str = "",
        human_cost: str,
        why_missed: str,
        upgrade_kind: str,
        upgrade_ref: str = "",
        justification: str = "",
        methodology_note: str = "",
        principle_id: str = "",
        principle_title: str = "",
        principle_axiom: str = "",
        auto_check: str = "",
        principle_action: str = "",
        event_log: ev.EventLog | None = None,
    ) -> ProcessReflection:
        root, sd_dir = resolve_project_roots(repo_root)
        hcost = (human_cost or "").strip()
        if hcost not in VALID_HUMAN_COSTS:
            raise BetaError(f"Invalid human_cost {hcost!r}; expected {VALID_HUMAN_COSTS}")
        why = (why_missed or "").strip()
        if not why:
            raise BetaError("why_missed cannot be empty")

        verify_upgrade_ref(root, upgrade_kind, upgrade_ref, justification=justification)

        rounds = self.load()
        if not rounds:
            raise BetaError("No beta rounds exist yet")
        target = rounds[-1] if not round_id else next((r for r in rounds if r.id == round_id), None)
        if target is None:
            raise BetaError(f"Beta round '{round_id}' not found")
        if not target.feedbacks:
            raise BetaError(f"Beta round {target.id} has no feedback items to reflect on")

        target_fb_id = feedback_id.strip()
        if not target_fb_id:
            pending = target.unreflected_feedback_ids()
            target_fb_id = pending[0] if pending else target.feedbacks[-1].id
        if not any(f.id == target_fb_id for f in target.feedbacks):
            raise BetaError(f"Feedback '{target_fb_id}' not found in round {target.id}")

        fp_id = principle_id.strip()
        fp_action = principle_action.strip()
        fp_summary = ""
        fp_auto = auto_check.strip()
        preg = PrinciplesRegistry(sd_dir / "principles.yml")

        if principle_axiom.strip() and fp_auto:
            if not upgrade_ref.strip():
                raise BetaError("Distilling a first principle with auto_check requires a non-empty upgrade_ref")
            try:
                fp_obj, up_act = preg.upsert_principle(
                    root,
                    title=principle_title.strip() or why[:60],
                    axiom=principle_axiom.strip(),
                    auto_check=fp_auto,
                    check_ref=upgrade_ref.strip(),
                    principle_id=fp_id,
                    round_id=target.id,
                    reason=why,
                    event_log=event_log,
                )
            except PrinciplesError as e:
                raise BetaError(str(e)) from e
            preg.sync_to_agents_md(root / "AGENTS.md")
            fp_id = fp_obj.id
            fp_action = up_act
            fp_summary = fp_obj.axiom
            fp_auto = fp_obj.auto_check
        elif fp_id:
            fp_obj = preg.get(fp_id)
            if fp_obj is None:
                raise BetaError(f"Referenced principle_id not found in .superdev/principles.yml: {fp_id}")
            fp_action = fp_action or "reinforced"
            fp_summary = fp_obj.axiom
            fp_auto = fp_obj.auto_check

        reflection = ProcessReflection(
            feedback_id=target_fb_id,
            human_cost=hcost,
            why_missed=why,
            upgrade_kind=upgrade_kind,
            upgrade_ref=upgrade_ref.strip(),
            justification=justification.strip(),
            methodology_note=methodology_note.strip(),
            recorded_at=_now(),
            first_principle_id=fp_id,
            first_principle_action=fp_action,
            first_principle_summary=fp_summary,
            auto_check_added=fp_auto,
        )
        target.reflections = [r for r in target.reflections if r.feedback_id != target_fb_id]
        target.reflections.append(reflection)

        kb = KnowledgeBase(sd_dir / "kb.yml")
        kb_pattern = f"beta-{target.id.lower()}-{target_fb_id.lower()}"
        kb_note = (methodology_note.strip() or why) + f" [upgrade={upgrade_kind}:{upgrade_ref or 'external'}]"
        kb.record("pitfall", kb_pattern, kb_note)

        if not target.unreflected_feedback_ids() and target.status == "feedback_received":
            target.status = "evolving"
        self.save(rounds)

        if event_log is not None:
            event_log.append(
                ev.PROCESS_EVOLVED,
                {
                    "round_id": target.id,
                    "feedback_id": target_fb_id,
                    "human_cost": hcost,
                    "upgrade_kind": upgrade_kind,
                    "upgrade_ref": upgrade_ref.strip(),
                    "first_principle_id": fp_id,
                    "first_principle_action": fp_action,
                },
            )
        return reflection

    def can_advance_next_phase(self) -> tuple[bool, str]:
        latest = self.latest_round()
        if latest is None:
            return True, "no active beta gate"
        if latest.status == "approved":
            return True, f"beta round {latest.id} ({latest.version}) approved"
        return False, (
            f"beta round {latest.id} ({latest.version}) is in status '{latest.status}'; "
            "next phase is locked until human approves beta"
        )
