"""Ledger I/O: loading, validating, and atomically saving .superdev/plan.yml and status.yml.

Project-agnostic extension of superdev.ledger:
- Adds operating `mode` ("explore" | "strict") so 0->1 prototyping and late-stage
  hardening share one ledger format.
- Adds `owned_prefixes` so check.py works on any codebase (Python, JS/TS, Go, Rust)
  rather than hardcoding superdev's own directory layout.
- Adds `save_status` and `resolve_project_roots` helpers.
"""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

DEFAULT_STATUSES = [
    "draft", "ready", "assigned", "in_progress", "evidence_wait",
    "stuck", "escalated", "gating", "merged", "done",
]
VALID_MODES = ("explore", "strict")

_TASK_REQUIRED = ("id", "title", "status")
_LIST_FIELDS = ("files", "research", "depends_on")

_BIGDEV_STATUS_MAP = {
    "done": "done",
    "进行中": "in_progress",
    "待办": "ready",
}
_BIGDEV_DEFAULT_SIZE = "medium"
_BIGDEV_TOP_KNOWN = {"version", "module", "kind", "statuses", "modules", "tasks"}
_BIGDEV_TASK_KNOWN = {"id", "objective", "todo", "status", "depends_on", "files", "size", "research"}


class LedgerError(Exception):
    """Ledger file parsing or validation failed."""


@dataclass
class Task:
    """One task entry in the dispatch plan."""

    id: str
    title: str
    status: str
    files: list[str] = field(default_factory=list)
    size: str | None = None
    research: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)
    group: str | None = None
    research_notes: str = ""
    strategy: str = ""
    strategy_changes: int = 0

    @classmethod
    def from_dict(cls, raw: Any, index: int) -> "Task":
        if not isinstance(raw, dict):
            raise LedgerError(f"Task #{index} is not a mapping: {raw!r}")
        missing = [k for k in _TASK_REQUIRED if not raw.get(k)]
        if missing:
            where = f"Task {raw.get('id', f'#{index}')}"
            raise LedgerError(f"{where} is missing required fields: {', '.join(missing)}")
        for k in _LIST_FIELDS:
            if k in raw and raw[k] is not None and not isinstance(raw[k], list):
                raise LedgerError(
                    f"Task {raw['id']}: field {k} should be a list, got {type(raw[k]).__name__}"
                )
        return cls(
            id=str(raw["id"]),
            title=str(raw["title"]),
            status=str(raw["status"]),
            files=[str(x) for x in (raw.get("files") or [])],
            size=raw.get("size"),
            research=[str(x) for x in (raw.get("research") or [])],
            depends_on=[str(x) for x in (raw.get("depends_on") or [])],
            group=str(raw["group"]) if raw.get("group") is not None else None,
            research_notes=str(raw.get("research_notes") or ""),
            strategy=str(raw.get("strategy") or ""),
            strategy_changes=int(raw.get("strategy_changes") or 0),
        )

    def to_dict(self) -> dict:
        d: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "status": self.status,
        }
        if self.size is not None:
            d["size"] = self.size
        if self.group is not None:
            d["group"] = self.group
        d["files"] = list(self.files)
        d["research"] = list(self.research)
        d["depends_on"] = list(self.depends_on)
        if self.research_notes:
            d["research_notes"] = self.research_notes
        if self.strategy:
            d["strategy"] = self.strategy
        if self.strategy_changes:
            d["strategy_changes"] = self.strategy_changes
        return d


@dataclass
class Plan:
    """A dispatch plan (in-memory form of .superdev/plan.yml)."""

    project: str
    kind: str = ""
    version: str = ""
    mode: str = "strict"
    owned_prefixes: list[str] = field(default_factory=list)
    statuses: list[str] = field(default_factory=lambda: list(DEFAULT_STATUSES))
    modules: list[dict] = field(default_factory=list)
    tasks: list[Task] = field(default_factory=list)
    compat_notes: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def from_dict(cls, raw: dict) -> "Plan":
        if not raw.get("project"):
            raise LedgerError("Plan is missing required field 'project'")
        mode = str(raw.get("mode") or "strict").strip().lower()
        if mode not in VALID_MODES:
            raise LedgerError(f"Plan 'mode' must be one of {VALID_MODES}, got {mode!r}")
        raw_prefixes = raw.get("owned_prefixes") or []
        if not isinstance(raw_prefixes, list):
            raise LedgerError("Plan 'owned_prefixes' should be a list of path prefixes")
        statuses = list(DEFAULT_STATUSES)
        if "statuses" in raw:
            if not isinstance(raw["statuses"], list) or not raw["statuses"]:
                raise LedgerError("Plan header 'statuses' must be a non-empty list")
            statuses = [str(s) for s in raw["statuses"]]
        modules = raw.get("modules") or []
        if not isinstance(modules, list) or any(not isinstance(m, dict) for m in modules):
            raise LedgerError("Plan 'modules' should be a list of module mappings")
        if "tasks" not in raw or not isinstance(raw["tasks"], list):
            raise LedgerError("Plan is missing the task list 'tasks' (write 'tasks: []' even when empty)")
        tasks = [Task.from_dict(t, i + 1) for i, t in enumerate(raw["tasks"])]
        return cls(
            project=str(raw["project"]),
            kind=str(raw.get("kind") or ""),
            version=str(raw.get("version") or ""),
            mode=mode,
            owned_prefixes=[str(p) for p in raw_prefixes],
            statuses=statuses,
            modules=list(modules),
            tasks=tasks,
        )

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"project": self.project}
        if self.kind:
            d["kind"] = self.kind
        if self.version:
            d["version"] = self.version
        d["mode"] = self.mode
        if self.owned_prefixes:
            d["owned_prefixes"] = list(self.owned_prefixes)
        d["statuses"] = list(self.statuses)
        d["modules"] = list(self.modules)
        d["tasks"] = [t.to_dict() for t in self.tasks]
        return d


def resolve_project_roots(path_hint: Path | str) -> tuple[Path, Path]:
    """Given either repo_root or repo_root/.superdev, return (repo_root, superdev_dir)."""
    p = Path(path_hint).resolve()
    if p.name == ".superdev":
        return p.parent, p
    if (p / ".superdev").is_dir():
        return p, p / ".superdev"
    if (p / "plan.yml").is_file() and p.name != ".superdev":
        # Legacy/custom ledger directory directly holding plan.yml
        return p.parent, p
    return p, p / ".superdev"


def find_superdev_dir(start: Path | str) -> Path | None:
    """Walk upwards from start looking for a .superdev directory."""
    cur = Path(start).resolve()
    if cur.is_file():
        cur = cur.parent
    for candidate in (cur, *cur.parents):
        sd = candidate / ".superdev"
        if sd.is_dir():
            return sd
    return None


def _read_yaml_mapping(path: Path | str, what: str) -> dict:
    path = Path(path)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)
    except FileNotFoundError:
        raise LedgerError(f"{what} not found: {path}") from None
    except yaml.YAMLError as e:
        raise LedgerError(f"{what} has a YAML syntax error: {path}\n{e}") from e
    if not isinstance(data, dict):
        raise LedgerError(f"{what} top level should be a mapping, got {type(data).__name__}: {path}")
    return data


def atomic_write(path: Path, text: str) -> None:
    """Write a temp file in the same directory and os.replace atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def load_plan(path: Path | str) -> Plan:
    return Plan.from_dict(_read_yaml_mapping(path, "Plan file"))


def save_plan(plan: Plan, path: Path | str) -> None:
    path = Path(path)
    text = yaml.safe_dump(plan.to_dict(), allow_unicode=True, sort_keys=False, default_flow_style=False)
    atomic_write(path, text)


def load_status(path: Path | str) -> dict:
    path = Path(path)
    data = _read_yaml_mapping(path, "Status file")
    raw_modules = data.get("modules") or []
    if not isinstance(raw_modules, list):
        raise LedgerError(f"Status file 'modules' should be a list: {path}")
    modules = []
    for i, m in enumerate(raw_modules, start=1):
        if not isinstance(m, dict) or not m.get("repo"):
            raise LedgerError(f"Status file module #{i} is missing the 'repo' field: {path}")
        entry = dict(m)
        entry.setdefault("last_green", None)
        modules.append(entry)
    metrics = data.get("metrics") or []
    if not isinstance(metrics, list) or any(not isinstance(x, dict) for x in metrics):
        raise LedgerError(f"Status file 'metrics' should be a list of metric mappings: {path}")
    return {"project": data.get("project"), "modules": modules, "metrics": metrics}


def save_status(data: dict, path: Path | str) -> None:
    path = Path(path)
    text = yaml.safe_dump(data, allow_unicode=True, sort_keys=False, default_flow_style=False)
    atomic_write(path, text)


def update_task_status(plan_path: Path | str, task_id: str, new_status: str) -> Plan:
    plan = load_plan(plan_path)
    if new_status not in plan.statuses:
        raise LedgerError(f"Illegal status '{new_status}', legal values: {', '.join(plan.statuses)}")
    for task in plan.tasks:
        if task.id == task_id:
            task.status = new_status
            save_plan(plan, plan_path)
            return plan
    raise LedgerError(f"Task '{task_id}' not found: {plan_path}")


def set_mode(plan_path: Path | str, mode: str) -> Plan:
    m = mode.strip().lower()
    if m not in VALID_MODES:
        raise LedgerError(f"Invalid mode {mode!r}, expected one of {VALID_MODES}")
    plan = load_plan(plan_path)
    plan.mode = m
    save_plan(plan, plan_path)
    return plan


def validate_basic(plan: Plan) -> None:
    problems: list[str] = []
    if not plan.statuses:
        problems.append("Status enumeration is empty; cannot validate task statuses")
    seen: set[str] = set()
    for task in plan.tasks:
        if task.id in seen:
            problems.append(f"Duplicate task id: {task.id}")
        seen.add(task.id)
    ids = {t.id for t in plan.tasks}
    for task in plan.tasks:
        for dep in task.depends_on:
            if dep not in ids:
                problems.append(f"Task {task.id} depends_on references a nonexistent task: {dep}")
        if plan.statuses and task.status not in plan.statuses:
            problems.append(
                f"Task {task.id} status '{task.status}' is not in the legal enumeration ({len(plan.statuses)} legal values)"
            )
    if problems:
        raise LedgerError(
            f"Ledger basic validation failed with {len(problems)} problem(s):\n"
            + "\n".join(f"- {p}" for p in problems)
        )


def load_bigdev_plan(path: Path | str) -> Plan:
    """Read a legacy bigdev plan into a superdev_agy Plan (read-only compatibility)."""
    raw = _read_yaml_mapping(path, "bigdev plan file")
    notes: list[str] = []
    project = str(raw.get("module") or "").strip()
    if not project:
        project = Path(path).stem
        notes.append(f"Missing 'module' field; project falls back to the file name: {project}")

    raw_tasks = raw.get("tasks")
    if not isinstance(raw_tasks, list):
        raise LedgerError(f"bigdev plan is missing the task list 'tasks': {path}")

    tasks: list[Task] = []
    ignored_task_fields: set[str] = set()
    defaulted_tasks = 0
    unmapped_statuses: list[str] = []
    for i, t in enumerate(raw_tasks, start=1):
        if not isinstance(t, dict) or not t.get("id"):
            raise LedgerError(f"bigdev plan task #{i} is missing required field 'id': {path}")
        raw_status = str(t.get("status") or "").strip()
        status = _BIGDEV_STATUS_MAP.get(raw_status)
        if status is None:
            status = "draft"
            unmapped_statuses.append(f"{t['id']}:'{raw_status or 'missing'}'")
        objective = str(t.get("objective") or "").strip()
        todo = str(t.get("todo") or "").strip()
        title = objective or (Path(todo).stem if todo else "") or str(t["id"])
        depends = t.get("depends_on")
        if not isinstance(depends, list):
            depends = []
        files = t.get("files") if isinstance(t.get("files"), list) else []
        research = t.get("research") if isinstance(t.get("research"), list) else []
        size = str(t.get("size") or "").strip() or _BIGDEV_DEFAULT_SIZE
        if not (isinstance(t.get("files"), list) and t.get("size") and isinstance(t.get("research"), list)):
            defaulted_tasks += 1
        tasks.append(
            Task(
                id=str(t["id"]),
                title=title,
                status=status,
                files=list(files or []),
                size=size,
                research=list(research or []),
                depends_on=[str(d) for d in depends],
            )
        )
        ignored_task_fields.update(str(k) for k in t if k not in _BIGDEV_TASK_KNOWN)

    ignored_top = sorted(str(k) for k in raw if k not in _BIGDEV_TOP_KNOWN)
    if ignored_top:
        notes.append(f"Ignored top-level fields: {', '.join(ignored_top)}")
    if ignored_task_fields:
        notes.append(f"Ignored task fields: {', '.join(sorted(ignored_task_fields))}")
    if defaulted_tasks:
        notes.append(f"{defaulted_tasks} task(s) missing files/size/research; filled with defaults")
    if unmapped_statuses:
        notes.append(f"Task statuses mapped to draft: {', '.join(unmapped_statuses)}")

    modules = [m for m in (raw.get("modules") or []) if isinstance(m, dict)]
    plan = Plan(
        project=project,
        kind=str(raw.get("kind") or ""),
        version=str(raw.get("version") or ""),
        statuses=list(DEFAULT_STATUSES),
        modules=modules,
        tasks=tasks,
    )
    plan.compat_notes = notes
    return plan


def _git_head(project_dir: Path) -> str | None:
    try:
        proc = subprocess.run(
            ["git", "-C", str(project_dir), "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10, check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip() or None


def init_last_green(project_dir: Path | str) -> str:
    """Write initial status.yml if absent; return the first module's last_green."""
    project_dir = Path(project_dir)
    status_path = project_dir / "status.yml"
    if status_path.exists():
        data = load_status(status_path)
        modules = data.get("modules") or []
        first = modules[0].get("last_green") if modules else None
        return str(first) if first else "unverified"
    repo_root, _ = resolve_project_roots(project_dir)
    last_green = _git_head(repo_root) or _git_head(project_dir) or "unverified"
    payload = {
        "project": repo_root.name,
        "modules": [{"repo": ".", "last_green": last_green}],
        "metrics": [],
    }
    save_status(payload, status_path)
    return last_green
