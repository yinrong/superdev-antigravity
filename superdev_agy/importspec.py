"""spec-kit importer: convert plan.md / tasks.md checklists into .superdev/plan.yml."""

from __future__ import annotations

import re
from pathlib import Path

from superdev_agy import check
from superdev_agy.ledger import Plan, Task, save_plan

__all__ = ["SpecImportError", "import_spec", "MAX_TASKS", "MIN_RECOMMENDED"]

MAX_TASKS = 50
MIN_RECOMMENDED = 10

_CHECKBOX_RE = re.compile(r"^\s*[-*]\s+\[\s\]\s*(.+?)\s*$")
_NUMBERED_RE = re.compile(r"^\s*\d+[.、)]\s*(.+?)\s*$")
_SPEC_FILES = ("plan.md", "tasks.md")


class SpecImportError(ImportError):
    """spec-kit directory cannot be imported."""


def _size_of(title: str) -> str:
    if len(title) < 20:
        return "trivial"
    if len(title) < 60:
        return "small"
    return "medium"


def _find_spec_file(spec_dir: Path) -> Path:
    for name in _SPEC_FILES:
        candidate = spec_dir / name
        if candidate.is_file():
            return candidate
    raise SpecImportError(f"no plan.md or tasks.md found in spec-kit directory: {spec_dir}")


def _parse_titles(text: str) -> list[str]:
    titles: list[str] = []
    for line in text.splitlines():
        m = _CHECKBOX_RE.match(line)
        if m is None:
            m = _NUMBERED_RE.match(line)
        if m is not None:
            titles.append(m.group(1))
    return titles


def import_spec(
    spec_dir: str | Path,
    out_plan_path: str | Path,
    repo: str | Path = ".",
    max_tasks: int = MAX_TASKS,
) -> Plan:
    spec_dir = Path(spec_dir)
    out_plan_path = Path(out_plan_path)
    spec_file = _find_spec_file(spec_dir)
    titles = _parse_titles(spec_file.read_text(encoding="utf-8"))
    if not titles:
        raise SpecImportError(f"task checklist is empty: {spec_file}")
    if len(titles) > max_tasks:
        raise SpecImportError(
            f"task count {len(titles)} exceeds import cap {max_tasks}: split before importing"
        )

    tasks = [
        Task(id=f"spec-{i:03d}", title=title, status="ready", files=[], size=_size_of(title))
        for i, title in enumerate(titles, start=1)
    ]
    plan = Plan(project=spec_dir.name or "spec", kind="spec-kit", modules=[{"repo": str(repo)}], tasks=tasks)
    out_plan_path.parent.mkdir(parents=True, exist_ok=True)
    save_plan(plan, out_plan_path)

    warnings = check.check_plan(plan, knowledge_dir=repo)
    if len(tasks) < MIN_RECOMMENDED:
        warnings.append(
            f"warning: task count {len(tasks)} is fewer than recommended minimum {MIN_RECOMMENDED}"
        )
    plan.warnings = warnings
    return plan
