"""First-principles iteration invariants ledger (.superdev/principles.yml).

Captures and revises the irreducible engineering axioms derived from human beta
feedback, tying every principle to a concrete, on-disk automated verification
(`check_ref`) synced deterministically into `AGENTS.md`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from superdev_agy import events as ev
from superdev_agy.ledger import atomic_write

__all__ = [
    "PrinciplesError",
    "FirstPrinciple",
    "PrinciplesRegistry",
    "PRINCIPLES_START_MARKER",
    "PRINCIPLES_END_MARKER",
    "RECOMMENDED_MAX_PRINCIPLES",
]

PRINCIPLES_START_MARKER = "<!-- superdev-agy:principles:start -->"
PRINCIPLES_END_MARKER = "<!-- superdev-agy:principles:end -->"
RECOMMENDED_MAX_PRINCIPLES = 12


class PrinciplesError(Exception):
    """First-principles ledger or check verification error."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class FirstPrinciple:
    """One versioned first-principle invariant bound to an automated check."""

    id: str
    title: str
    axiom: str
    auto_check: str
    check_ref: str
    revision: int = 1
    source_rounds: list[str] = field(default_factory=list)
    history: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "FirstPrinciple":
        if not isinstance(raw, dict):
            raise PrinciplesError(f"Principle #{idx} must be a mapping")
        pid = str(raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        axiom = str(raw.get("axiom") or "").strip()
        auto_check = str(raw.get("auto_check") or "").strip()
        check_ref = str(raw.get("check_ref") or "").strip()
        if not pid or not title or not axiom or not auto_check or not check_ref:
            raise PrinciplesError(
                f"Principle #{idx} requires non-empty id, title, axiom, auto_check, and check_ref"
            )
        rev = int(raw.get("revision") or 1)
        if rev < 1:
            raise PrinciplesError(f"Principle {pid} revision must be >= 1, got {rev}")
        src_rounds = raw.get("source_rounds") or []
        hist = raw.get("history") or []
        if not isinstance(src_rounds, list) or not isinstance(hist, list):
            raise PrinciplesError(f"Principle {pid} source_rounds and history must be lists")
        return cls(
            id=pid,
            title=title,
            axiom=axiom,
            auto_check=auto_check,
            check_ref=check_ref,
            revision=rev,
            source_rounds=[str(r) for r in src_rounds if str(r).strip()],
            history=[dict(h) for h in hist if isinstance(h, dict)],
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "axiom": self.axiom,
            "auto_check": self.auto_check,
            "check_ref": self.check_ref,
            "revision": self.revision,
            "source_rounds": list(self.source_rounds),
            "history": [dict(h) for h in self.history],
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class PrinciplesRegistry:
    """Manages .superdev/principles.yml and fenced sync into AGENTS.md."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[FirstPrinciple]:
        if not self.path.exists():
            return []
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise PrinciplesError(f"Invalid YAML in {self.path}: {e}") from e
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise PrinciplesError(f"principles.yml must be a mapping: {self.path}")
        items_raw = raw.get("principles") or []
        if not isinstance(items_raw, list):
            raise PrinciplesError("principles.yml 'principles' must be a list")
        items = [FirstPrinciple.from_dict(p, i) for i, p in enumerate(items_raw, 1)]
        seen: set[str] = set()
        for p in items:
            if p.id in seen:
                raise PrinciplesError(f"Duplicate principle id: {p.id}")
            seen.add(p.id)
        return items

    def save(self, principles: list[FirstPrinciple]) -> None:
        data = {"principles": [p.to_dict() for p in principles]}
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.path, text)

    def _next_id(self, principles: list[FirstPrinciple]) -> str:
        max_n = 0
        for p in principles:
            if p.id.startswith("FP-") and p.id[3:].isdigit():
                max_n = max(max_n, int(p.id[3:]))
        return f"FP-{max_n + 1:02d}"

    def get(self, principle_id: str) -> FirstPrinciple | None:
        pid = (principle_id or "").strip()
        for p in self.load():
            if p.id == pid:
                return p
        return None

    def upsert_principle(
        self,
        repo_root: str | Path,
        *,
        title: str,
        axiom: str,
        auto_check: str,
        check_ref: str,
        principle_id: str = "",
        round_id: str = "",
        reason: str = "",
        event_log: ev.EventLog | None = None,
    ) -> tuple[FirstPrinciple, str]:
        """Add or revise a first principle after verifying its on-disk `check_ref`."""
        c_title = (title or "").strip()
        c_axiom = (axiom or "").strip()
        c_check = (auto_check or "").strip()
        c_ref = (check_ref or "").strip()
        if not c_title or not c_axiom or not c_check or not c_ref:
            raise PrinciplesError("title, axiom, auto_check, and check_ref must all be non-empty")

        from superdev_agy.beta import BetaError, verify_upgrade_ref

        try:
            verify_upgrade_ref(repo_root, "rule_or_checklist", c_ref)
        except BetaError as e:
            raise PrinciplesError(str(e)) from e

        principles = self.load()
        ts = _now()
        pid = (principle_id or "").strip()
        r_clean = (round_id or "").strip()
        r_why = (reason or "").strip()

        existing = next((p for p in principles if p.id == pid), None) if pid else None
        if existing is not None:
            existing.revision += 1
            existing.title = c_title
            existing.axiom = c_axiom
            existing.auto_check = c_check
            existing.check_ref = c_ref
            existing.updated_at = ts
            if r_clean and r_clean not in existing.source_rounds:
                existing.source_rounds.append(r_clean)
            existing.history.append({
                "revision": existing.revision,
                "action": "revised",
                "round_id": r_clean,
                "reason": r_why,
                "axiom": c_axiom,
                "auto_check": c_check,
                "check_ref": c_ref,
                "updated_at": ts,
            })
            self.save(principles)
            action = "revised"
            result = existing
        else:
            new_id = pid or self._next_id(principles)
            created = FirstPrinciple(
                id=new_id,
                title=c_title,
                axiom=c_axiom,
                auto_check=c_check,
                check_ref=c_ref,
                revision=1,
                source_rounds=[r_clean] if r_clean else [],
                history=[
                    {
                        "revision": 1,
                        "action": "added",
                        "round_id": r_clean,
                        "reason": r_why,
                        "axiom": c_axiom,
                        "auto_check": c_check,
                        "check_ref": c_ref,
                        "updated_at": ts,
                    }
                ],
                created_at=ts,
                updated_at=ts,
            )
            principles.append(created)
            self.save(principles)
            action = "added"
            result = created

        if event_log is not None:
            event_log.append(
                ev.PRINCIPLE_REVISED,
                {
                    "principle_id": result.id,
                    "action": action,
                    "revision": result.revision,
                    "round_id": r_clean,
                    "check_ref": result.check_ref,
                },
            )
        return result, action

    def revisions_for_rounds(self, round_ids: set[str]) -> list[dict[str, Any]]:
        """Return first-principle revisions tied to any round ID in `round_ids`."""
        cleaned = {str(r).strip() for r in round_ids if str(r).strip()}
        if not cleaned:
            return []
        out: list[dict[str, Any]] = []
        for p in self.load():
            matched = [h for h in p.history if str(h.get("round_id") or "").strip() in cleaned]
            if not matched:
                continue
            latest = matched[-1]
            out.append({
                "id": p.id,
                "title": p.title,
                "action": str(latest.get("action") or "revised"),
                "revision": int(latest.get("revision") or p.revision),
                "axiom": str(latest.get("axiom") or p.axiom),
                "auto_check": str(latest.get("auto_check") or p.auto_check),
                "check_ref": str(latest.get("check_ref") or p.check_ref),
                "reason": str(latest.get("reason") or ""),
            })
        return out

    def render_markdown_block(self) -> str:
        principles = self.load()
        lines = [
            PRINCIPLES_START_MARKER,
            "## Iteration First Principles & Auto-Checks (Managed by superdev-agy)",
            "",
        ]
        if not principles:
            lines.append("_No first-principle auto-checks distilled yet._")
        else:
            for p in principles:
                lines.append(
                    f"- **[{p.id} rev.{p.revision}] {p.title}**: {p.axiom} "
                    f"| auto-check: {p.auto_check} (`{p.check_ref}`)"
                )
        lines.append("")
        lines.append(PRINCIPLES_END_MARKER)
        return "\n".join(lines)

    def sync_to_agents_md(self, agents_md_path: str | Path) -> Path:
        target = Path(agents_md_path)
        block = self.render_markdown_block()
        if not target.exists():
            content = "# Project Engineering Rules\n\n" + block + "\n"
            atomic_write(target, content)
            return target

        existing = target.read_text(encoding="utf-8")
        if PRINCIPLES_START_MARKER in existing and PRINCIPLES_END_MARKER in existing:
            start_idx = existing.index(PRINCIPLES_START_MARKER)
            end_idx = existing.index(PRINCIPLES_END_MARKER) + len(PRINCIPLES_END_MARKER)
            updated = existing[:start_idx] + block + existing[end_idx:]
        else:
            sep = (
                "\n\n"
                if existing and not existing.endswith("\n\n")
                else ("\n" if existing and not existing.endswith("\n") else "")
            )
            updated = existing + sep + block + "\n"
        atomic_write(target, updated)
        return target
