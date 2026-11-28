"""Beta delivery & zero-bother process self-evolution ledger (.superdev/beta.yml).

Enforces the two-track loop around every human beta round:
1. Pre-beta readiness: strict mode verifies contract checks, fresh green gate,
   fresh 100% PASS Review Council, 0 open testless UFBs, and no duplicate active send.
2. Send beta via Feishu (<=5 lines, <=150 chars) -> round enters `awaiting_feedback`
   (Stop hook allows clean idle wait; `can_advance_next_phase` blocks next milestone).
3. Human replies with feedback -> auto-creates linked Intake + UFB (`feedback_received`).
4. Dual-track requirement before re-release or Stop completion:
   - Track A: `ProcessReflection` analyzing human cost (read/action/reply/thinking) and
     upgrading the lightest effective layer (`test_or_gate` > `rule_or_checklist` >
     `workflow_or_node` > `new_role` > `external_only`) with verified on-disk `upgrade_ref`.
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
from superdev_agy.evidence import verify_evidence
from superdev_agy.feishu import (
    FeishuTransport,
    classify_reply,
    format_beta_message,
)
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.gate import GatePipeline
from superdev_agy.intake import IntakeLedger
from superdev_agy.ledger import atomic_write, load_plan, resolve_project_roots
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
    "BetaRound",
    "BetaLedger",
    "verify_upgrade_ref",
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
    """Verify that a ProcessReflection points to a real persisted upgrade, not empty prose."""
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

    # Fallback: treat raw ref as a repo-relative file path
    if not (root / ref).is_file():
        raise BetaError(f"Referenced upgrade_ref file not found: {ref}")


class BetaLedger:
    """Manages .superdev/beta.yml and the Feishu Beta self-evolution lifecycle."""

    def __init__(self, superdev_dir: str | Path):
        self.superdev_dir = Path(superdev_dir)
        self.path = self.superdev_dir / "beta.yml"

    def load(self) -> list[BetaRound]:
        if not self.path.exists():
            return []
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise BetaError(f"Invalid YAML in {self.path}: {e}") from e
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise BetaError(f"beta.yml must be a mapping: {self.path}")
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

    def save(self, rounds: list[BetaRound]) -> None:
        data = {"rounds": [r.to_dict() for r in rounds]}
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.path, text)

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
        event_log: ev.EventLog | None = None,
    ) -> tuple[BetaRound, str]:
        root, sd_dir = resolve_project_roots(repo_root)
        issues = self.check_pre_beta_readiness(root)
        if issues:
            raise BetaError("Pre-beta readiness check failed:\n- " + "\n- ".join(issues))

        msg = format_beta_message(version, summary, preview_url=preview_url)
        fp = compute_tree_fingerprint(root)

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

        rounds = self.load()
        for prev in rounds:
            if prev.status == "evolving":
                prev.status = "superseded"

        new_round = BetaRound(
            id=self._next_round_id(rounds),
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
        )
        rounds.append(new_round)
        self.save(rounds)

        if event_log is not None:
            event_log.append(
                ev.BETA_SENT,
                {
                    "round_id": new_round.id,
                    "iteration": new_round.iteration,
                    "version": new_round.version,
                    "fingerprint": fp,
                    "dry_run": dry_run,
                },
            )
        return new_round, msg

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

        # Combine multiple rapid consecutive user messages cleanly unless one is a direct reply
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

        reflection = ProcessReflection(
            feedback_id=target_fb_id,
            human_cost=hcost,
            why_missed=why,
            upgrade_kind=upgrade_kind,
            upgrade_ref=upgrade_ref.strip(),
            justification=justification.strip(),
            methodology_note=methodology_note.strip(),
            recorded_at=_now(),
        )
        target.reflections = [r for r in target.reflections if r.feedback_id != target_fb_id]
        target.reflections.append(reflection)

        # Distill reflection lesson into module KnowledgeBase for future iterations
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
