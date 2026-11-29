"""Project-agnostic 11-rule contract validator (superdev's 8 checks + parallel disjointness + UFB/council/intake)."""

from __future__ import annotations

import sys
from pathlib import Path, PurePosixPath
from typing import Callable

from superdev_agy import research
from superdev_agy.council import CouncilError, CouncilRegistry
from superdev_agy.evidence import scan_backdoors
from superdev_agy.intake import IntakeError, IntakeLedger
from superdev_agy.ledger import LedgerError, Plan, Task, load_plan, resolve_project_roots, validate_basic
from superdev_agy.ufb import UfbError, UfbLedger

__all__ = ["check_plan", "check_project", "main"]

MIN_TASKS = 1
MAX_TASKS = 50
_DONE_STATUSES = frozenset({"done", "merged"})
_ACTIVE_STATUSES = frozenset({"ready", "assigned", "in_progress"})
_REPRO_ID_PREFIX = "repro:"
_REPRO_SUFFIXES = (".sh", ".py", ".ps1", ".mjs", ".js")

_Add = Callable[[str], None]


def _norm_path(raw: str) -> str:
    return raw.replace("\\", "/").strip()


def _is_safe_relative(norm: str) -> bool:
    if not norm or norm.startswith("/") or (len(norm) >= 2 and norm[1] == ":"):
        return False
    parts = PurePosixPath(norm).parts
    if ".." in parts:
        return False
    if parts and parts[0] == ".git":
        return False
    return True


def check_plan(plan: Plan, *, knowledge_dir: str | Path | None = None) -> list[str]:
    """Run all plan-level contract checks and return a deduplicated list of issues."""
    errors: list[str] = []
    seen: set[str] = set()

    def add(msg: str) -> None:
        if msg not in seen:
            seen.add(msg)
            errors.append(msg)

    _check_task_count(plan, add)
    _check_basic_and_cycles(plan, add)
    _check_parallel_readiness(plan, add)
    _check_parallel_disjoint_files(plan, add)
    _check_files_owned(plan, add)
    _check_strategy_cites(plan, add)
    root = Path(knowledge_dir) if knowledge_dir is not None else Path.cwd()
    _check_repro_scripts(plan, root, add)
    _check_budgets(plan, add)
    return errors


def check_project(project_dir: str | Path) -> list[str]:
    """Full project check: check_plan + council schema + UFB test integrity + strict-mode intake."""
    repo_root, sd_dir = resolve_project_roots(project_dir)
    plan_path = sd_dir / "plan.yml"
    try:
        plan = load_plan(plan_path)
    except LedgerError as e:
        return [str(e)]

    problems = check_plan(plan, knowledge_dir=repo_root)

    # Rule 9: Council schema validity
    try:
        CouncilRegistry(sd_dir).load_roles()
    except CouncilError as e:
        problems.append(f"Council config invalid: {e}")

    # Rule 10: UFB test_ref integrity and backdoor check
    try:
        ufb_items = UfbLedger(sd_dir / "ufb.yml").load()
        for item in ufb_items:
            if item.test_ref:
                tpath = repo_root / item.test_ref
                if not tpath.is_file():
                    problems.append(f"UFB {item.id} linked test_ref missing on disk: {item.test_ref}")
                else:
                    hits = scan_backdoors([tpath])
                    if hits:
                        problems.append(f"UFB {item.id} test failed zero-backdoor check: {hits[0]}")
    except UfbError as e:
        problems.append(f"UFB ledger invalid: {e}")

    # Rule 11: Strict-mode unclassified intake items
    try:
        unclassified = IntakeLedger(sd_dir / "intake.yml").unclassified()
        if plan.mode == "strict" and unclassified:
            ids = ", ".join(it.id for it in unclassified)
            problems.append(
                f"Strict mode: {len(unclassified)} unclassified intake item(s) ({ids}) must be classified & embedded"
            )
    except IntakeError as e:
        problems.append(f"Intake ledger invalid: {e}")

    # Rule 12: Beta ledger schema & reflection upgrade_ref integrity
    beta_rounds = []
    try:
        from superdev_agy.beta import BetaError, BetaLedger, verify_upgrade_ref

        beta_ledger = BetaLedger(sd_dir)
        beta_rounds = beta_ledger.load()
        pending_ai = beta_ledger.load_pending_ai_caught()
        for br in beta_rounds:
            if br.status == "evolving":
                missing = br.unreflected_feedback_ids()
                if missing:
                    problems.append(
                        f"Beta round {br.id} is evolving with unreflected feedback: {', '.join(missing)}"
                    )
                for ref in br.reflections:
                    try:
                        verify_upgrade_ref(repo_root, ref.upgrade_kind, ref.upgrade_ref, ref.justification)
                    except BetaError as e:
                        problems.append(f"Beta round {br.id} reflection {ref.feedback_id}: {e}")
    except BetaError as e:
        problems.append(f"Beta ledger invalid: {e}")
        pending_ai = []

    # Rule 13: First-principles auto-check refs & AI-caught fix_ref integrity
    try:
        from superdev_agy.beta import BetaError, verify_upgrade_ref
        from superdev_agy.principles import PrinciplesError, PrinciplesRegistry

        fp_list = PrinciplesRegistry(sd_dir / "principles.yml").load()
        fp_ids = {fp.id for fp in fp_list}
        for fp in fp_list:
            try:
                verify_upgrade_ref(repo_root, "rule_or_checklist", fp.check_ref)
            except BetaError as e:
                problems.append(f"First principle {fp.id} check_ref invalid: {e}")

        for br in beta_rounds:
            for ref in br.reflections:
                if ref.first_principle_id and ref.first_principle_id not in fp_ids:
                    problems.append(
                        f"Beta round {br.id} reflection {ref.feedback_id} references missing principle {ref.first_principle_id}"
                    )
            if br.delivery_brief is not None:
                for ai in br.delivery_brief.ai_caught_issues:
                    if ai.fix_ref:
                        try:
                            verify_upgrade_ref(repo_root, "test_or_gate", ai.fix_ref)
                        except BetaError as e:
                            problems.append(f"Beta round {br.id} AI-caught {ai.id} fix_ref invalid: {e}")
        for ai in pending_ai:
            if ai.fix_ref:
                try:
                    verify_upgrade_ref(repo_root, "test_or_gate", ai.fix_ref)
                except BetaError as e:
                    problems.append(f"Pending AI-caught {ai.id} fix_ref invalid: {e}")
    except PrinciplesError as e:
        problems.append(f"Principles ledger invalid: {e}")

    return problems


def _check_task_count(plan: Plan, add: _Add) -> None:
    n = len(plan.tasks)
    if n == 0:
        add(f"Task count is 0: a plan needs at least {MIN_TASKS} task(s)")
    elif n > MAX_TASKS:
        add(f"Warning: task count {n} exceeds {MAX_TASKS}; split granularity is too coarse")


def _check_basic_and_cycles(plan: Plan, add: _Add) -> None:
    try:
        validate_basic(plan)
    except LedgerError as e:
        for line in str(e).splitlines():
            line = line.strip()
            if line.startswith("- "):
                add(line[2:])
    _check_cycles(plan.tasks, add)


def _check_cycles(tasks: list[Task], add: _Add) -> None:
    by_id = {t.id: t for t in tasks}
    WHITE, GRAY, BLACK = 0, 1, 2
    color = dict.fromkeys(by_id, WHITE)
    stack: list[str] = []

    def visit(tid: str) -> None:
        color[tid] = GRAY
        stack.append(tid)
        for dep in by_id[tid].depends_on:
            if dep not in by_id:
                continue
            if color[dep] == GRAY:
                cycle = stack[stack.index(dep):] + [dep]
                add(f"Dependency cycle: {' -> '.join(cycle)}")
            elif color[dep] == WHITE:
                visit(dep)
        stack.pop()
        color[tid] = BLACK

    for tid in by_id:
        if color[tid] == WHITE:
            visit(tid)


def _check_parallel_readiness(plan: Plan, add: _Add) -> None:
    limit = sum(int(m.get("max_workers") or 0) for m in plan.modules)
    if limit <= 0:
        return
    status_of = {t.id: t.status for t in plan.tasks}
    ready = [
        t.id
        for t in plan.tasks
        if t.status == "ready" and all(status_of.get(d) in _DONE_STATUSES for d in t.depends_on)
    ]
    if len(ready) > limit:
        add(
            f"Warning: {len(ready)} tasks ready in parallel ({', '.join(ready)}), "
            f"exceeding the sum of max_workers ({limit})"
        )


def _ancestors_map(tasks: list[Task]) -> dict[str, set[str]]:
    by_id = {t.id: t for t in tasks}
    cache: dict[str, set[str]] = {}

    def walk(tid: str, visiting: set[str]) -> set[str]:
        if tid in cache:
            return cache[tid]
        if tid in visiting:
            return set()
        visiting.add(tid)
        anc: set[str] = set()
        task = by_id.get(tid)
        if task is not None:
            for dep in task.depends_on:
                anc.add(dep)
                anc.update(walk(dep, visiting))
        visiting.remove(tid)
        cache[tid] = anc
        return anc

    for t in tasks:
        walk(t.id, set())
    return cache


def _check_parallel_disjoint_files(plan: Plan, add: _Add) -> None:
    """Two active/dispatchable tasks without a dependency ordering cannot claim the same file."""
    status_of = {t.id: t.status for t in plan.tasks}
    dispatchable: list[Task] = []
    for t in plan.tasks:
        if t.status in ("assigned", "in_progress"):
            dispatchable.append(t)
        elif t.status == "ready" and all(status_of.get(d) in _DONE_STATUSES for d in t.depends_on):
            dispatchable.append(t)

    ancestors = _ancestors_map(plan.tasks)
    for i in range(len(dispatchable)):
        a = dispatchable[i]
        files_a = {_norm_path(f) for f in a.files if f}
        if not files_a:
            continue
        for j in range(i + 1, len(dispatchable)):
            b = dispatchable[j]
            if a.id in ancestors.get(b.id, set()) or b.id in ancestors.get(a.id, set()):
                continue
            files_b = {_norm_path(f) for f in b.files if f}
            overlap = sorted(files_a & files_b)
            if overlap:
                add(
                    f"Parallel file ownership collision between {a.id} and {b.id}: {', '.join(overlap)}"
                )


def _check_files_owned(plan: Plan, add: _Add) -> None:
    prefixes = tuple(_norm_path(p) for p in plan.owned_prefixes if _norm_path(p))
    for task in plan.tasks:
        for path in task.files:
            norm = _norm_path(str(path))
            if not _is_safe_relative(norm):
                add(f"Task {task.id} file path is unsafe or outside repository: {path}")
                continue
            if prefixes:
                allowed = norm.startswith(".superdev/") or any(
                    norm == pref.rstrip("/") or norm.startswith(pref) for pref in prefixes
                )
                if not allowed:
                    add(
                        f"Task {task.id} file out of bounds: {path} "
                        f"(allowed owned_prefixes: {', '.join(prefixes)})"
                    )


def _check_strategy_cites(plan: Plan, add: _Add) -> None:
    for task in plan.tasks:
        changes = getattr(task, "strategy_changes", 0)
        if not changes:
            continue
        notes = getattr(task, "research_notes", "")
        strategy = getattr(task, "strategy", "")
        if not notes:
            add(f"Task {task.id} has strategy changes but no research_notes")
        elif strategy and not research.strategy_cites(str(strategy), str(notes)):
            add(f"Task {task.id} strategy does not cite any research_notes keywords")


def _check_repro_scripts(plan: Plan, root: Path, add: _Add) -> None:
    for task in plan.tasks:
        if not task.id.startswith(_REPRO_ID_PREFIX):
            continue
        scripts = [str(f) for f in task.files if str(f).lower().endswith(_REPRO_SUFFIXES)]
        if not scripts:
            add(
                f"Task {task.id} is a repro task; its files must include a {'/'.join(_REPRO_SUFFIXES)} script"
            )
        elif not any((root / f).is_file() for f in scripts):
            add(f"Task {task.id}'s repro script does not exist under {root}: {', '.join(scripts)}")


def _check_budgets(plan: Plan, add: _Add) -> None:
    for task in plan.tasks:
        if task.size is None:
            add(f"Task {task.id} has no size declared; research budget cannot be tiered")
            continue
        try:
            research.budget(task.size)
        except research.ResearchError as e:
            add(f"Task {task.id}: {e}")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or len(argv) > 2:
        print("Usage: python -m superdev_agy.check <plan.yml> [repo_root]", file=sys.stderr)
        return 2
    target = Path(argv[0])
    if len(argv) == 1 and target.name == "plan.yml" and target.parent.name == ".superdev":
        problems = check_project(target.parent.parent)
    else:
        try:
            plan = load_plan(target)
        except LedgerError as e:
            print(f"Failed to load plan: {e}", file=sys.stderr)
            return 1
        root = Path(argv[1]) if len(argv) == 2 else (target.parent.parent if target.parent.name == ".superdev" else Path.cwd())
        problems = check_plan(plan, knowledge_dir=root)
    if problems:
        print(f"Validation found {len(problems)} problem(s):")
        for p in problems:
            print(f"- {p}")
        return 1
    print("Validation passed: 0 problems")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
