"""Permanent Review Council (.superdev/council.yml + .superdev/council_runs/latest.json).

Solves ephemeral subagent review loss across sessions and stale approvals after late edits:
- Permanent reviewer definitions live in Git under `.superdev/council.yml`.
- Every run stores per-role verdicts bound to `compute_tree_fingerprint(repo_root)`.
- Any subsequent code/asset/test edit invalidates prior PASS verdicts automatically.
"""

from __future__ import annotations

import glob
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from superdev_agy import events as ev
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.ledger import atomic_write

__all__ = [
    "CouncilError",
    "CouncilRole",
    "RoleVerdict",
    "CouncilStatus",
    "CouncilRegistry",
]

VALID_VERDICTS = ("PASS", "FAIL")
VALID_MODEL_TIERS = ("inherit", "flash", "flash_lite", "pro")


class CouncilError(Exception):
    """Council schema, loading, or verdict validation error."""


@dataclass
class CouncilRole:
    id: str
    title: str
    prompt: str
    veto: bool = False
    required: bool = True
    required_artifacts: list[str] = field(default_factory=list)
    model_tier: str = "inherit"

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "CouncilRole":
        if not isinstance(raw, dict):
            raise CouncilError(f"Council role #{idx} must be a mapping")
        rid = str(raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        prompt = str(raw.get("prompt") or "").strip()
        if not rid or not title or not prompt:
            raise CouncilError(f"Council role #{idx} requires id, title, and prompt")
        tier = str(raw.get("model_tier") or "inherit").strip()
        if tier not in VALID_MODEL_TIERS:
            raise CouncilError(f"Council role {rid} invalid model_tier {tier!r}")
        arts = raw.get("required_artifacts") or []
        if not isinstance(arts, list):
            raise CouncilError(f"Council role {rid} required_artifacts must be a list")
        return cls(
            id=rid,
            title=title,
            prompt=prompt,
            veto=bool(raw.get("veto", False)),
            required=bool(raw.get("required", True)),
            required_artifacts=[str(a) for a in arts],
            model_tier=tier,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "prompt": self.prompt,
            "veto": self.veto,
            "required": self.required,
            "required_artifacts": list(self.required_artifacts),
            "model_tier": self.model_tier,
        }


@dataclass(frozen=True)
class RoleVerdict:
    role_id: str
    verdict: str
    summary: str = ""
    evidence: list[str] = field(default_factory=list)
    blocking_issues: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "RoleVerdict":
        verdict = str(raw.get("verdict") or "").strip().upper()
        if verdict not in VALID_VERDICTS:
            raise CouncilError(f"Invalid verdict {verdict!r} for role {raw.get('role_id')!r}")
        return cls(
            role_id=str(raw.get("role_id") or "").strip(),
            verdict=verdict,
            summary=str(raw.get("summary") or ""),
            evidence=[str(x) for x in (raw.get("evidence") or [])],
            blocking_issues=[str(x) for x in (raw.get("blocking_issues") or [])],
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "role_id": self.role_id,
            "verdict": self.verdict,
            "summary": self.summary,
            "evidence": list(self.evidence),
            "blocking_issues": list(self.blocking_issues),
        }


@dataclass(frozen=True)
class CouncilStatus:
    ok: bool
    fingerprint: str
    missing_roles: list[str] = field(default_factory=list)
    stale_roles: list[str] = field(default_factory=list)
    failed_roles: list[str] = field(default_factory=list)
    missing_artifacts: list[str] = field(default_factory=list)
    reason: str = ""


def _artifact_exists(repo_root: Path, pattern: str) -> bool:
    """Check exact relative file path or glob pattern has >= 1 non-empty file."""
    if any(ch in pattern for ch in ("*", "?", "[")):
        matches = [Path(p) for p in glob.glob(str(repo_root / pattern), recursive=True)]
        return any(p.is_file() and p.stat().st_size > 0 for p in matches)
    target = repo_root / pattern
    return target.is_file() and target.stat().st_size > 0


class CouncilRegistry:
    """Manages .superdev/council.yml and .superdev/council_runs/."""

    def __init__(self, superdev_dir: str | Path):
        self.superdev_dir = Path(superdev_dir)
        self.council_path = self.superdev_dir / "council.yml"
        self.runs_dir = self.superdev_dir / "council_runs"
        self.latest_path = self.runs_dir / "latest.json"

    def load_roles(self) -> list[CouncilRole]:
        if not self.council_path.exists():
            return []
        try:
            raw = yaml.safe_load(self.council_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise CouncilError(f"Invalid YAML in {self.council_path}: {e}") from e
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise CouncilError(f"council.yml must be a mapping: {self.council_path}")
        roles_raw = raw.get("roles") or []
        if not isinstance(roles_raw, list):
            raise CouncilError("council.yml 'roles' must be a list")
        roles = [CouncilRole.from_dict(r, i) for i, r in enumerate(roles_raw, 1)]
        seen: set[str] = set()
        for r in roles:
            if r.id in seen:
                raise CouncilError(f"Duplicate council role id: {r.id}")
            seen.add(r.id)
        return roles

    def save_roles(self, roles: list[CouncilRole]) -> None:
        data = {"roles": [r.to_dict() for r in roles]}
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.council_path, text)

    def add_role(self, role: CouncilRole) -> list[CouncilRole]:
        roles = self.load_roles()
        for idx, existing in enumerate(roles):
            if existing.id == role.id:
                roles[idx] = role
                self.save_roles(roles)
                return roles
        roles.append(role)
        self.save_roles(roles)
        return roles

    def record_verdicts(
        self,
        verdicts: list[RoleVerdict],
        tree_fingerprint: str,
        event_log: ev.EventLog | None = None,
        run_id: str | None = None,
    ) -> dict[str, Any]:
        roles_by_id = {r.id: r for r in self.load_roles()}
        for v in verdicts:
            if v.role_id not in roles_by_id:
                raise CouncilError(f"Unknown council role in verdict: {v.role_id}")
        now = datetime.now(timezone.utc).isoformat()
        rid = run_id or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        payload = {
            "run_id": rid,
            "tree_fingerprint": tree_fingerprint,
            "recorded_at": now,
            "verdicts": {v.role_id: v.to_dict() for v in verdicts},
        }
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        text = json.dumps(payload, indent=2, ensure_ascii=False)
        atomic_write(self.latest_path, text)
        atomic_write(self.runs_dir / f"{rid}.json", text)
        if event_log is not None:
            passed = sum(1 for v in verdicts if v.verdict == "PASS")
            failed = sum(1 for v in verdicts if v.verdict == "FAIL")
            event_log.append(
                ev.COUNCIL_RUN,
                {
                    "run_id": rid,
                    "tree_fingerprint": tree_fingerprint,
                    "passed": passed,
                    "failed": failed,
                },
            )
        return payload

    def load_latest_run(self) -> dict[str, Any] | None:
        if not self.latest_path.exists():
            return None
        try:
            data = json.loads(self.latest_path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None
        return data if isinstance(data, dict) else None

    def evaluate_freshness(self, repo_root: str | Path) -> CouncilStatus:
        root = Path(repo_root).resolve()
        current_fp = compute_tree_fingerprint(root)
        roles = self.load_roles()
        required_roles = [r for r in roles if r.required]
        if not required_roles:
            return CouncilStatus(ok=True, fingerprint=current_fp, reason="no required council roles")

        latest = self.load_latest_run()
        if latest is None:
            return CouncilStatus(
                ok=False,
                fingerprint=current_fp,
                missing_roles=[r.id for r in required_roles],
                reason="no council review run recorded yet",
            )

        run_fp = str(latest.get("tree_fingerprint") or "")
        verdicts_map = latest.get("verdicts") or {}
        is_fresh = run_fp == current_fp

        missing: list[str] = []
        stale: list[str] = []
        failed: list[str] = []
        missing_arts: list[str] = []

        for role in required_roles:
            for art in role.required_artifacts:
                if not _artifact_exists(root, art):
                    missing_arts.append(f"{role.id}:{art}")
            v = verdicts_map.get(role.id)
            if not isinstance(v, dict):
                missing.append(role.id)
                continue
            verdict = str(v.get("verdict") or "").upper()
            if verdict != "PASS":
                failed.append(role.id)
            elif not is_fresh:
                stale.append(role.id)

        ok = not (missing or stale or failed or missing_arts)
        reasons: list[str] = []
        if missing:
            reasons.append(f"missing roles: {', '.join(missing)}")
        if failed:
            reasons.append(f"failed roles: {', '.join(failed)}")
        if stale:
            reasons.append(f"stale verdicts after edits: {', '.join(stale)}")
        if missing_arts:
            reasons.append(f"missing required artifacts: {', '.join(missing_arts)}")

        return CouncilStatus(
            ok=ok,
            fingerprint=current_fp,
            missing_roles=missing,
            stale_roles=stale,
            failed_roles=failed,
            missing_artifacts=missing_arts,
            reason="; ".join(reasons) if reasons else "all required council roles fresh and PASS",
        )
