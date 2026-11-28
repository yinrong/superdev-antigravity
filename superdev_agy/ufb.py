"""User Feedback Bug (UFB) zero-regression ledger (.superdev/ufb.yml).

Every user-reported defect gets a monotonic ID (UFB-01, UFB-02, ...).
An open UFB cannot be verified/closed until:
1. It links to a concrete automated test file on disk (`test_ref`).
2. That test file passes static anti-backdoor checks.
3. The current gate receipt fingerprint matches the repository tree fingerprint.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from superdev_agy import events as ev
from superdev_agy.ledger import atomic_write

__all__ = ["UfbError", "UfbItem", "UfbLedger"]

VALID_UFB_STATUSES = ("open", "test_added", "verified")


class UfbError(Exception):
    """UFB ledger error."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class UfbItem:
    id: str
    title: str
    repro_steps: str = ""
    source: str = "user"
    status: str = "open"
    test_ref: str = ""
    verified_fingerprint: str = ""
    created_at: str = ""
    updated_at: str = ""

    @classmethod
    def from_dict(cls, raw: Any, idx: int = 1) -> "UfbItem":
        if not isinstance(raw, dict):
            raise UfbError(f"UFB entry #{idx} must be a mapping")
        uid = str(raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        if not uid or not title:
            raise UfbError(f"UFB entry #{idx} requires id and title")
        status = str(raw.get("status") or "open").strip()
        if status not in VALID_UFB_STATUSES:
            raise UfbError(f"UFB {uid} invalid status {status!r}")
        return cls(
            id=uid,
            title=title,
            repro_steps=str(raw.get("repro_steps") or ""),
            source=str(raw.get("source") or "user"),
            status=status,
            test_ref=str(raw.get("test_ref") or ""),
            verified_fingerprint=str(raw.get("verified_fingerprint") or ""),
            created_at=str(raw.get("created_at") or ""),
            updated_at=str(raw.get("updated_at") or ""),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "repro_steps": self.repro_steps,
            "source": self.source,
            "status": self.status,
            "test_ref": self.test_ref,
            "verified_fingerprint": self.verified_fingerprint,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class UfbLedger:
    """Manages .superdev/ufb.yml."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[UfbItem]:
        if not self.path.exists():
            return []
        try:
            raw = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        except yaml.YAMLError as e:
            raise UfbError(f"Invalid YAML in {self.path}: {e}") from e
        if raw is None:
            return []
        if not isinstance(raw, dict):
            raise UfbError(f"ufb.yml must be a mapping: {self.path}")
        items_raw = raw.get("items") or []
        if not isinstance(items_raw, list):
            raise UfbError("ufb.yml 'items' must be a list")
        items = [UfbItem.from_dict(r, i) for i, r in enumerate(items_raw, 1)]
        seen: set[str] = set()
        for it in items:
            if it.id in seen:
                raise UfbError(f"Duplicate UFB id: {it.id}")
            seen.add(it.id)
        return items

    def save(self, items: list[UfbItem]) -> None:
        data = {"items": [it.to_dict() for it in items]}
        text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
        atomic_write(self.path, text)

    def _next_id(self, items: list[UfbItem]) -> str:
        max_num = 0
        for it in items:
            if it.id.startswith("UFB-") and it.id[4:].isdigit():
                max_num = max(max_num, int(it.id[4:]))
        return f"UFB-{max_num + 1:02d}"

    def add(
        self,
        title: str,
        repro_steps: str = "",
        source: str = "user",
        event_log: ev.EventLog | None = None,
    ) -> UfbItem:
        title = (title or "").strip()
        if not title:
            raise UfbError("UFB title cannot be empty")
        items = self.load()
        ts = _now()
        item = UfbItem(
            id=self._next_id(items),
            title=title,
            repro_steps=repro_steps,
            source=source,
            status="open",
            created_at=ts,
            updated_at=ts,
        )
        items.append(item)
        self.save(items)
        if event_log is not None:
            event_log.append(ev.UFB_CREATED, {"ufb_id": item.id, "title": item.title, "source": source})
        return item

    def link_test(self, ufb_id: str, test_ref: str) -> UfbItem:
        test_ref = (test_ref or "").strip()
        if not test_ref:
            raise UfbError("test_ref cannot be empty")
        items = self.load()
        for it in items:
            if it.id == ufb_id:
                it.test_ref = test_ref
                it.status = "test_added"
                it.updated_at = _now()
                self.save(items)
                return it
        raise UfbError(f"UFB '{ufb_id}' not found")

    def mark_verified(
        self,
        ufb_id: str,
        repo_root: str | Path,
        gate_receipt_fingerprint: str,
        event_log: ev.EventLog | None = None,
    ) -> UfbItem:
        from superdev_agy.evidence import scan_backdoors
        from superdev_agy.fingerprint import compute_tree_fingerprint

        root = Path(repo_root).resolve()
        items = self.load()
        for it in items:
            if it.id != ufb_id:
                continue
            if not it.test_ref:
                raise UfbError(f"UFB '{ufb_id}' has no linked test_ref")
            test_path = root / it.test_ref
            if not test_path.is_file():
                raise UfbError(f"UFB '{ufb_id}' test file does not exist: {it.test_ref}")
            hits = scan_backdoors([test_path])
            if hits:
                raise UfbError(f"UFB '{ufb_id}' test file failed backdoor scan: {hits[0]}")
            current_fp = compute_tree_fingerprint(root)
            if not gate_receipt_fingerprint or gate_receipt_fingerprint != current_fp:
                raise UfbError(
                    f"UFB '{ufb_id}' cannot be verified without a fresh green gate receipt matching the current tree"
                )
            it.status = "verified"
            it.verified_fingerprint = current_fp
            it.updated_at = _now()
            self.save(items)
            if event_log is not None:
                event_log.append(
                    ev.UFB_VERIFIED,
                    {"ufb_id": it.id, "test_ref": it.test_ref, "fingerprint": current_fp},
                )
            return it
        raise UfbError(f"UFB '{ufb_id}' not found")

    def open_without_test(self, repo_root: str | Path) -> list[UfbItem]:
        root = Path(repo_root).resolve()
        missing: list[UfbItem] = []
        for it in self.load():
            if not it.test_ref or not (root / it.test_ref).is_file():
                missing.append(it)
            elif it.status == "open":
                missing.append(it)
        return missing
