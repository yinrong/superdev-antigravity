"""Research discipline: budget tiers, bilingual citation checks, and module KnowledgeBase (.superdev/kb.yml)."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

import yaml

if TYPE_CHECKING:
    from superdev_agy.projection import Projection

__all__ = [
    "ResearchError",
    "Budget",
    "budget",
    "can_research",
    "strategy_cites",
    "KnowledgeBase",
    "derive_from_events",
    "sync_from_projection",
]


class ResearchError(Exception):
    """Research discipline violation."""


@dataclass(frozen=True)
class Budget:
    max_calls: int | None
    needs_approval: bool = False


_BUDGET_TABLE: dict[str, tuple[int | None, bool]] = {
    "trivial": (0, False),
    "small": (2, False),
    "medium": (10, False),
    "large": (None, True),
}


def budget(size: str) -> Budget:
    key = str(size).strip().lower()
    if key not in _BUDGET_TABLE:
        raise ResearchError(f"Unknown task size: {size!r}, valid values: {sorted(_BUDGET_TABLE)}")
    max_calls, needs_approval = _BUDGET_TABLE[key]
    return Budget(max_calls=max_calls, needs_approval=needs_approval)


def can_research(calls_used: int, size: str) -> bool:
    b = budget(size)
    if b.max_calls is None:
        return True
    return calls_used < b.max_calls


_BULLET_RE = re.compile(r"^(?:[-*•]|\d+[.、)]|[一二三四五六七八九十]+[、.])\s*")
_STOPWORDS = {
    "the", "a", "an", "to", "be", "is", "are", "was", "on", "for",
    "with", "if", "and", "or", "of", "in", "at", "it", "this", "that",
    "如果", "因为", "所以", "但是", "然后", "注意", "需要", "应该", "可能",
}


def _keywords(research_notes: str) -> list[str]:
    """Extract leading keywords across English and Chinese research note lines."""
    keywords: list[str] = []
    for raw in research_notes.splitlines():
        line = _BULLET_RE.sub("", raw.strip())
        if not line:
            continue
        # Handle both "keyword: description" (CJK or English) and "word description"
        head = re.split(r"[：:]", line, maxsplit=1)[0].strip()
        token = head.split()[0] if head.split() else ""
        token = token.rstrip("：:，,、；;。.")
        if len(token) < 2 or token.lower() in _STOPWORDS:
            continue
        keywords.append(token)
    return keywords


def strategy_cites(strategy_text: str, research_notes: str) -> bool:
    """Return True if strategy_text cites at least one keyword from research_notes."""
    text = (strategy_text or "").lower()
    return any(kw.lower() in text for kw in _keywords(research_notes or ""))


class KnowledgeBase:
    """Module knowledge base (.superdev/kb.yml): cross-task memory of worked paths & pitfalls."""

    KINDS = ("worked", "pitfall")

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._data: dict[str, list[dict[str, str]]] = {k: [] for k in self.KINDS}
        if not self.path.exists():
            return
        loaded = yaml.safe_load(self.path.read_text(encoding="utf-8"))
        if loaded is None:
            return
        if not isinstance(loaded, dict):
            raise ResearchError(f"Knowledge base file is not a mapping: {self.path}")
        for kind in self.KINDS:
            entries = loaded.get(kind)
            if entries is None:
                continue
            if not isinstance(entries, list):
                raise ResearchError(f"Knowledge base field {kind} is not a list: {self.path}")
            self._data[kind] = [dict(e) for e in entries]

    def record(self, kind: str, pattern: str, note: str) -> bool:
        self._check_kind(kind)
        if any(e.get("pattern") == pattern and e.get("note") == note for e in self._data[kind]):
            return False
        self._data[kind].append({"pattern": pattern, "note": note})
        self._save()
        return True

    def entries(self, kind: str) -> list[dict[str, str]]:
        self._check_kind(kind)
        return [dict(e) for e in self._data[kind]]

    def inject(self, size: str) -> str:
        key = str(size).strip().lower()
        if key == "trivial":
            return ""
        if key == "small":
            sections: tuple[tuple[str, list[dict[str, str]]], ...] = (("pitfall", self._data["pitfall"][:2]),)
        elif key in ("medium", "large"):
            sections = (("worked", self._data["worked"]), ("pitfall", self._data["pitfall"]))
        else:
            raise ResearchError(f"Unknown task size: {size!r}, valid values: trivial/small/medium/large")

        lines: list[str] = []
        for name, entries in sections:
            if not entries:
                continue
            lines.append(f"[{name}]")
            lines.extend(f"- {e['pattern']}: {e['note']}" for e in entries)
        return "\n".join(lines)

    def _check_kind(self, kind: str) -> None:
        if kind not in self.KINDS:
            raise ResearchError(f"Unknown knowledge kind: {kind!r}, valid values: {list(self.KINDS)}")

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            yaml.safe_dump(self._data, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )


_ERROR_LINE_RE = re.compile(r"^E\b|Traceback|Error|ERROR|FAILED|Exception|失败")


def _first_error_line(log_tail: str) -> str:
    lines = [ln.strip() for ln in (log_tail or "").splitlines()]
    for line in lines:
        if line and _ERROR_LINE_RE.search(line):
            return line
    for line in lines:
        if line:
            return line
    return ""


def _error_keyword(log_tail: str) -> str:
    line = _first_error_line(log_tail)
    if not line:
        return "unknown error"
    line = re.sub(r"^E\s+", "", line)
    tokens = line.split()
    keyword = tokens[0].strip("：:，,、；;。.`'\"()") if tokens else ""
    return keyword or line[:40]


def derive_from_events(rows: Iterable[Any]) -> list[tuple[str, str, str]]:
    by_task: dict[str, list[Any]] = {}
    for row in rows:
        by_task.setdefault(row["task_id"], []).append(row)

    records: list[tuple[str, str, str]] = []
    for task_id in sorted(by_task):
        attempts = sorted(by_task[task_id], key=lambda r: r["attempt"])
        greens = [bool(r["green"]) for r in attempts]
        first_red_log = next((r["log_tail"] for r in attempts if not bool(r["green"])), "")
        reds_before_green = 0
        for green in greens:
            if green:
                break
            reds_before_green += 1

        if any(greens) and reds_before_green >= 2:
            records.append((
                "worked",
                f"turned green after two reds: {_error_keyword(first_red_log)}",
                f"Task {task_id} turned green after {reds_before_green} consecutive reds; check before starting",
            ))
        elif any(greens) and reds_before_green == 0:
            records.append(("worked", "first-green path", f"{task_id} green on first attempt"))
        elif not any(greens):
            records.append((
                "pitfall",
                _error_keyword(first_red_log),
                f"Task {task_id} stayed red across {len(attempts)} attempt(s); do not repeat this path",
            ))
    return records


def sync_from_projection(kb: KnowledgeBase, projection: Projection, project: str) -> int:
    rows = projection.conn.execute(
        """
        SELECT re.task_id, re.attempt, re.green, re.log_tail
        FROM regression_events re
        JOIN tasks t ON t.task_id = re.task_id
        WHERE t.project = ?
        ORDER BY re.task_id, re.attempt
        """,
        (project,),
    ).fetchall()
    added = 0
    for kind, pattern, note in derive_from_events(rows):
        if kb.record(kind, pattern, note):
            added += 1
    return added
