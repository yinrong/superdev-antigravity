"""User Information Flow Pipeline (.superdev/intake.yml): capture -> clarify -> classify -> embed.

Prevents user instructions, review constraints, and bug reports from staying as
ephemeral chat messages that are forgotten on the next iteration.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from superdev_agy import events as ev
from superdev_agy.council import CouncilRegistry, CouncilRole
from superdev_agy.ledger import Task, atomic_write, load_plan, resolve_project_roots, save_plan
from superdev_agy.rules import RulesRegistry
from superdev_agy.ufb import UfbLedger

__all__ = ["IntakeError", "IntakeItem", "IntakeLedger", "VALID_KINDS", "VALID_STATUSES"]

VALID_KINDS = ("task", "council_role", "rule", "ufb", "spec_change")
VALID_STATUSES = ("captured", "clarified", "embedded", "rejected")


class IntakeError(Exception):
    """Intake ledger or classification error."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class IntakeItem:
    id: str
    text: str
    source: str = "user"
    status: str = "captured"
    kind: str = ""
    embedded_ref: str = ""
    clarifications: list[dict[str, str]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "IntakeItem":
        if not isinstance(raw, dict):
            raise IntakeError(f"Intake entry #{idx} must be a mapping")
        iid = str(raw.get("id") or "").strip()
        text = str(raw.get("text") or "").strip()
        if not iid or not text:
            raise IntakeError(f"Intake entry #{idx} requires id and text")
        status = str(raw.get("status") or "captured").strip()
        if status not in VALID_STATUSES:
            raise IntakeError(f"Intake {iid} invalid status {status!r}")
        kind = str(raw.get("kind") or "").strip()
        if kind and kind not in VALID_KINDS:
            raise IntakeError(f"Intake {iid} invalid kind {kind!r}")
        return cls(
            id=iid,
            text=text,
            source=str(raw.get("source") or "user"),
            status=status,
            kind=kind,
            embedded_ref=str(raw.get("embedded_ref") or ""),
            clarifications=[dict(c) for c in (raw.get("clarifications") or [])],
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "text": self.text,
            "source": self.source,
            "status": self.status,
            "kind": self.kind,
            "embedded_ref": self.embedded_ref,
            "clarifications": list(self.clarifications),
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class IntakeLedger:
    """Manages .superdev/intake.yml."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[IntakeItem]:
        if not self.path.exists():
            return []
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise IntakeError(f"Invalid YAML in {self.path}: {e}") from e
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise IntakeError(f"intake.yml must be a mapping: {self.path}")
        items_raw = raw.get("items") or []
        if not isinstance(items_raw, list):
            raise IntakeError("intake.yml 'items' must be a list")
        items = [IntakeItem.from_dict(r, i) for i, r in enumerate(items_raw, 1)]
        seen: set[str] = set()
        for it in items:
            if it.id in seen:
                raise IntakeError(f"Duplicate intake id: {it.id}")
            seen.add(it.id)
        return items

    def save(self, items: list[IntakeItem]) -> None:
        data = {"items": [it.to_dict() for it in items]}
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.path, text)

    def _next_id(self, items: list[IntakeItem]) -> str:
        max_num = 0
        for it in items:
            if it.id.startswith("IN-") and it.id[3:].isdigit():
                max_num = max(max_num, int(it.id[3:]))
        return f"IN-{max_num + 1:03d}"

    def capture(
        self,
        text: str,
        source: str = "user",
        event_log: ev.EventLog | None = None,
    ) -> IntakeItem:
        cleaned = (text or "").strip()
        if not cleaned:
            raise IntakeError("Intake text cannot be empty")
        items = self.load()
        ts = _now()
        item = IntakeItem(
            id=self._next_id(items),
            text=cleaned,
            source=source,
            status="captured",
            created_at=ts,
            updated_at=ts,
        )
        items.append(item)
        self.save(items)
        if event_log is not None:
            event_log.append(ev.INTAKE_CAPTURED, {"intake_id": item.id, "source": source})
        return item

    def record_clarification(
        self,
        item_id: str,
        question: str,
        answer: str,
        merged_text: str | None = None,
    ) -> IntakeItem:
        items = self.load()
        for it in items:
            if it.id == item_id:
                it.clarifications.append({"question": question, "answer": answer})
                if merged_text:
                    it.text = merged_text
                it.status = "clarified"
                it.updated_at = _now()
                self.save(items)
                return it
        raise IntakeError(f"Intake '{item_id}' not found")

    def reject(self, item_id: str, reason: str = "") -> IntakeItem:
        items = self.load()
        for it in items:
            if it.id == item_id:
                it.status = "rejected"
                if reason:
                    it.embedded_ref = f"rejected:{reason}"
                it.updated_at = _now()
                self.save(items)
                return it
        raise IntakeError(f"Intake '{item_id}' not found")

    def unclassified(self) -> list[IntakeItem]:
        return [it for it in self.load() if it.status in ("captured", "clarified")]

    def classify_and_embed(
        self,
        item_id: str,
        kind: str,
        target_kwargs: dict[str, Any] | None,
        project_dir: str | Path,
        event_log: ev.EventLog | None = None,
    ) -> IntakeItem:
        if kind not in VALID_KINDS:
            raise IntakeError(f"Invalid intake kind {kind!r}, expected one of {VALID_KINDS}")
        kwargs = dict(target_kwargs or {})
        repo_root, sd_dir = resolve_project_roots(project_dir)

        items = self.load()
        target_item: IntakeItem | None = None
        for it in items:
            if it.id == item_id:
                target_item = it
                break
        if target_item is None:
            raise IntakeError(f"Intake '{item_id}' not found")

        ref = ""
        if kind == "task":
            plan_path = sd_dir / "plan.yml"
            plan = load_plan(plan_path)
            task_id = str(kwargs.get("id") or f"T-{item_id.lower()}")
            if any(t.id == task_id for t in plan.tasks):
                raise IntakeError(f"Task '{task_id}' already exists in {plan_path}")
            task = Task(
                id=task_id,
                title=str(kwargs.get("title") or target_item.text),
                status=str(kwargs.get("status") or "ready"),
                files=[str(x) for x in (kwargs.get("files") or [])],
                size=str(kwargs.get("size") or "medium"),
                research=[str(x) for x in (kwargs.get("research") or [])],
                depends_on=[str(x) for x in (kwargs.get("depends_on") or [])],
            )
            plan.tasks.append(task)
            save_plan(plan, plan_path)
            ref = f"plan:{task.id}"

        elif kind == "council_role":
            reg = CouncilRegistry(sd_dir)
            role_id = str(kwargs.get("id") or f"role-{item_id.lower()}")
            role = CouncilRole(
                id=role_id,
                title=str(kwargs.get("title") or target_item.text[:60]),
                prompt=str(kwargs.get("prompt") or target_item.text),
                veto=bool(kwargs.get("veto", False)),
                required=bool(kwargs.get("required", True)),
                required_artifacts=[str(x) for x in (kwargs.get("required_artifacts") or [])],
                model_tier=str(kwargs.get("model_tier") or "inherit"),
            )
            reg.add_role(role)
            ref = f"council:{role.id}"

        elif kind == "rule":
            rules_reg = RulesRegistry(sd_dir / "rules.yml")
            rule_id = str(kwargs.get("id") or f"R-{item_id.lower()}")
            rule = rules_reg.add_rule(
                rule_id=rule_id,
                title=str(kwargs.get("title") or target_item.text[:60]),
                description=str(kwargs.get("description") or target_item.text),
                severity=str(kwargs.get("severity") or "must"),
                event_log=event_log,
            )
            if kwargs.get("sync_agents_md", True):
                rules_reg.sync_to_agents_md(repo_root / "AGENTS.md")
            ref = f"rule:{rule.id}"

        elif kind == "ufb":
            ufb = UfbLedger(sd_dir / "ufb.yml")
            u_item = ufb.add(
                title=str(kwargs.get("title") or target_item.text),
                repro_steps=str(kwargs.get("repro_steps") or target_item.text),
                source=target_item.source,
                event_log=event_log,
            )
            if kwargs.get("test_ref"):
                ufb.link_test(u_item.id, str(kwargs["test_ref"]))
            ref = f"ufb:{u_item.id}"

        elif kind == "spec_change":
            doc_path = str(kwargs.get("doc_path") or "docs/REQUIREMENTS.md")
            ref = f"spec:{doc_path}"

        target_item.kind = kind
        target_item.status = "embedded"
        target_item.embedded_ref = ref
        target_item.updated_at = _now()
        self.save(items)

        if event_log is not None:
            event_log.append(
                ev.INTAKE_CLASSIFIED,
                {"intake_id": target_item.id, "kind": kind, "embedded_ref": ref},
            )
        return target_item
