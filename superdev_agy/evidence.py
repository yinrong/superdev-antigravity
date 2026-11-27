"""Zero-backdoor static scanner and persistent gate evidence receipts."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.ledger import atomic_write

__all__ = [
    "DEFAULT_BACKDOOR_PATTERNS",
    "GateReceipt",
    "scan_backdoors",
    "save_gate_receipt",
    "load_gate_receipt",
    "verify_evidence",
]

DEFAULT_BACKDOOR_PATTERNS: tuple[str, ...] = (
    r"\?debug=",
    r"\bbypass_auth\b",
    r"\bskip_onboarding\b",
    r"\bmock_only_e2e\b",
    r"\bforce_skip_gate\b",
)


@dataclass(frozen=True)
class GateReceipt:
    green: bool
    tree_fingerprint: str
    steps_run: list[str] = field(default_factory=list)
    mock_only: bool = False
    evidence_paths: list[str] = field(default_factory=list)
    recorded_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "green": self.green,
            "tree_fingerprint": self.tree_fingerprint,
            "steps_run": list(self.steps_run),
            "mock_only": self.mock_only,
            "evidence_paths": list(self.evidence_paths),
            "recorded_at": self.recorded_at or datetime.now(timezone.utc).isoformat(),
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "GateReceipt":
        return cls(
            green=bool(raw.get("green", False)),
            tree_fingerprint=str(raw.get("tree_fingerprint") or ""),
            steps_run=[str(s) for s in (raw.get("steps_run") or [])],
            mock_only=bool(raw.get("mock_only", False)),
            evidence_paths=[str(p) for p in (raw.get("evidence_paths") or [])],
            recorded_at=str(raw.get("recorded_at") or ""),
        )


def scan_backdoors(
    file_paths: Sequence[str | Path],
    forbidden_patterns: Sequence[str] = DEFAULT_BACKDOOR_PATTERNS,
) -> list[str]:
    """Scan test files for shortcut/backdoor bypass patterns. Returns human-readable hits."""
    compiled = [(pat, re.compile(pat)) for pat in forbidden_patterns]
    hits: list[str] = []
    for raw_path in file_paths:
        p = Path(raw_path)
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            for pat, rx in compiled:
                if rx.search(line):
                    hits.append(f"{p.as_posix()}:{lineno}: matched forbidden backdoor pattern {pat!r}")
    return hits


def save_gate_receipt(superdev_dir: str | Path, receipt: GateReceipt) -> Path:
    path = Path(superdev_dir) / "gate_receipt.json"
    atomic_write(path, json.dumps(receipt.to_dict(), indent=2, ensure_ascii=False))
    return path


def load_gate_receipt(superdev_dir: str | Path) -> GateReceipt | None:
    path = Path(superdev_dir) / "gate_receipt.json"
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    return GateReceipt.from_dict(raw) if isinstance(raw, dict) else None


def verify_evidence(
    repo_root: str | Path,
    required_artifacts: Sequence[str] = (),
    require_real: bool = False,
) -> tuple[bool, str]:
    """Verify gate receipt is green, matches current tree_fingerprint, and required artifacts exist."""
    root = Path(repo_root).resolve()
    sd_dir = root / ".superdev"
    receipt = load_gate_receipt(sd_dir)
    if receipt is None:
        return False, "missing .superdev/gate_receipt.json (run `superdev-agy gate run`)"
    if not receipt.green:
        return False, "latest gate receipt is RED"
    current_fp = compute_tree_fingerprint(root)
    if receipt.tree_fingerprint != current_fp:
        return False, "gate receipt is stale (workspace modified after last gate run)"
    if require_real and receipt.mock_only:
        return False, "latest gate receipt is mock_only; real-machine or live E2E evidence required"
    missing: list[str] = []
    for rel in required_artifacts:
        target = root / rel
        if not target.is_file() or target.stat().st_size == 0:
            missing.append(rel)
    if missing:
        return False, f"missing or empty evidence artifacts: {', '.join(missing)}"
    return True, "evidence verified fresh and green"
