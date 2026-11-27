"""Permanent project rules (.superdev/rules.yml) synced deterministically to AGENTS.md."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from superdev_agy import events as ev
from superdev_agy.ledger import atomic_write

__all__ = ["RulesError", "ProjectRule", "RulesRegistry", "START_MARKER", "END_MARKER"]

START_MARKER = "<!-- superdev-agy:rules:start -->"
END_MARKER = "<!-- superdev-agy:rules:end -->"
VALID_SEVERITIES = ("must", "should")


class RulesError(Exception):
    """Rules registry error."""


@dataclass
class ProjectRule:
    id: str
    title: str
    description: str
    severity: str = "must"
    created_at: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "ProjectRule":
        if not isinstance(raw, dict):
            raise RulesError(f"Rule #{idx} must be a mapping")
        rid = str(raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        desc = str(raw.get("description") or "").strip()
        if not rid or not title or not desc:
            raise RulesError(f"Rule #{idx} requires id, title, and description")
        sev = str(raw.get("severity") or "must").strip().lower()
        if sev not in VALID_SEVERITIES:
            raise RulesError(f"Rule {rid} invalid severity {sev!r}")
        return cls(
            id=rid,
            title=title,
            description=desc,
            severity=sev,
            created_at=str(raw.get("created_at") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "severity": self.severity,
            "created_at": self.created_at,
        }


class RulesRegistry:
    """Manages .superdev/rules.yml and fenced sync into AGENTS.md."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[ProjectRule]:
        if not self.path.exists():
            return []
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise RulesError(f"Invalid YAML in {self.path}: {e}") from e
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise RulesError(f"rules.yml must be a mapping: {self.path}")
        items = raw.get("rules") or []
        if not isinstance(items, list):
            raise RulesError("rules.yml 'rules' must be a list")
        return [ProjectRule.from_dict(r, i) for i, r in enumerate(items, 1)]

    def save(self, rules: list[ProjectRule]) -> None:
        data = {"rules": [r.to_dict() for r in rules]}
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.path, text)

    def add_rule(
        self,
        rule_id: str,
        title: str,
        description: str,
        severity: str = "must",
        event_log: ev.EventLog | None = None,
    ) -> ProjectRule:
        rules = self.load()
        ts = datetime.now(timezone.utc).isoformat()
        rule = ProjectRule(
            id=rule_id.strip(),
            title=title.strip(),
            description=description.strip(),
            severity=severity.strip().lower(),
            created_at=ts,
        )
        for i, existing in enumerate(rules):
            if existing.id == rule.id:
                rules[i] = rule
                break
        else:
            rules.append(rule)
        self.save(rules)
        if event_log is not None:
            event_log.append(ev.RULE_SYNCED, {"rule_id": rule.id, "severity": rule.severity})
        return rule

    def render_markdown_block(self) -> str:
        rules = self.load()
        lines = [START_MARKER, "## Permanent Project Rules (Managed by superdev-agy)", ""]
        if not rules:
            lines.append("_No permanent rules registered yet._")
        else:
            for r in rules:
                tag = "MUST" if r.severity == "must" else "SHOULD"
                lines.append(f"- **[{r.id}] ({tag}) {r.title}**: {r.description}")
        lines.append("")
        lines.append(END_MARKER)
        return "\n".join(lines)

    def sync_to_agents_md(self, agents_md_path: str | Path) -> Path:
        target = Path(agents_md_path)
        block = self.render_markdown_block()
        if not target.exists():
            content = "# Project Engineering Rules\n\n" + block + "\n"
            atomic_write(target, content)
            return target

        existing = target.read_text(encoding="utf-8")
        if START_MARKER in existing and END_MARKER in existing:
            start_idx = existing.index(START_MARKER)
            end_idx = existing.index(END_MARKER) + len(END_MARKER)
            updated = existing[:start_idx] + block + existing[end_idx:]
        else:
            sep = "\n\n" if existing and not existing.endswith("\n\n") else ("\n" if existing and not existing.endswith("\n") else "")
            updated = existing + sep + block + "\n"
        atomic_write(target, updated)
        return target
