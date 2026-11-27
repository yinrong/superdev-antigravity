"""Red-green loop discipline script: branch at green, roll back on red, 2-red forced research, repro split."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from superdev_agy.engines import Engine, GitOps, RegressionRunner
from superdev_agy.events import REPRO_SPLIT, ROUND_GREEN, ROUND_RED, TASK_STUCK, EventLog
from superdev_agy.ledger import Task, load_plan, save_plan
from superdev_agy.research import KnowledgeBase, strategy_cites

__all__ = [
    "MAX_ATTEMPTS",
    "LOG_TAIL_LINES",
    "REASON_NO_CITATION",
    "REASON_CITED",
    "TaskSpec",
    "RoundResult",
    "tail_lines",
    "RedGreenLoop",
    "split_repro_task",
]

MAX_ATTEMPTS = 2
LOG_TAIL_LINES = 200

REASON_NO_CITATION = "Strategy change cites no research"
REASON_CITED = "Strategy change cites research"


@dataclass
class TaskSpec:
    id: str
    module: str
    base: str
    title: str = ""
    size: str = "medium"
    research_notes: str = ""
    strategy: str = ""
    strategy_changes: int = 0


@dataclass
class RoundResult:
    green: bool = False
    stuck: bool = False
    reason: str = ""
    attempts: int = 0
    log_tail: str = ""


def tail_lines(text: str, limit: int = LOG_TAIL_LINES) -> str:
    lines = text.splitlines()
    if len(lines) <= limit:
        return text
    return "\n".join(lines[-limit:])


def split_repro_task(
    plan_path: str | Path,
    parent_task_id: str,
    case_id: str,
    repro_script: str,
    event_log: EventLog | None = None,
) -> Task:
    """Create a `repro:<case_id>` micro-task and block parent_task_id on it."""
    plan = load_plan(plan_path)
    repro_id = case_id if case_id.startswith("repro:") else f"repro:{case_id}"
    parent = next((t for t in plan.tasks if t.id == parent_task_id), None)
    if parent is None:
        raise ValueError(f"Parent task {parent_task_id!r} not found in {plan_path}")

    existing = next((t for t in plan.tasks if t.id == repro_id), None)
    if existing is None:
        repro_task = Task(
            id=repro_id,
            title=f"Minimal reproduction for {parent_task_id}: {case_id}",
            status="ready",
            files=[repro_script],
            size="small",
            depends_on=[],
        )
        plan.tasks.append(repro_task)
    else:
        repro_task = existing
        if repro_script not in repro_task.files:
            repro_task.files.append(repro_script)

    if repro_id not in parent.depends_on:
        parent.depends_on.append(repro_id)
    save_plan(plan, plan_path)

    if event_log is not None:
        event_log.append(
            REPRO_SPLIT,
            {"parent_task_id": parent_task_id, "repro_task_id": repro_id, "script": repro_script},
        )
    return repro_task


class RedGreenLoop:
    """Branch at green -> implement -> judge green -> roll back on red / research after 2 reds."""

    def __init__(
        self,
        engine: Engine,
        runner: RegressionRunner,
        git_ops: GitOps,
        event_log: EventLog,
        knowledge_base: KnowledgeBase | None = None,
    ):
        self.engine = engine
        self.runner = runner
        self.git = git_ops
        self.log = event_log
        self.kb = knowledge_base

    def round(self, task: TaskSpec) -> RoundResult:
        if not task.base:
            raise ValueError(f"Task {task.id} is missing its green base; refusing to start")

        base = self.git.rev_parse(task.base)
        self.git.checkout_b(f"superdev/{task.id}", base)

        context = ""
        task_desc = f"{task.id} {task.title}".strip()
        for attempt in range(1, MAX_ATTEMPTS + 1):
            summary = self.engine.run_round(task_desc, context)
            result = self.runner.run(task.module)
            tail = tail_lines(result.log_tail)

            if result.green:
                self.log.append(
                    ROUND_GREEN,
                    {
                        "task_id": task.id,
                        "attempt": attempt,
                        "commit_sha": result.commit_sha,
                        "summary": summary,
                    },
                )
                return RoundResult(green=True, attempts=attempt, log_tail=tail)

            if attempt < MAX_ATTEMPTS:
                self.log.append(
                    ROUND_RED,
                    {
                        "task_id": task.id,
                        "attempt": attempt,
                        "commit_sha": result.commit_sha,
                        "log_tail_lines": len(tail.splitlines()),
                    },
                )
                self.git.reset_hard(base)
                context = f"{context}\n{tail}" if context else tail
                continue

            # On second consecutive red, always roll back damaged working tree cleanly too
            self.git.reset_hard(base)

            research_notes = task.research_notes
            if self.kb is not None:
                injected = self.kb.inject(task.size)
                if injected:
                    research_notes = (
                        f"{research_notes}\n{injected}" if research_notes else injected
                    )
            if not task.strategy_changes or not strategy_cites(task.strategy, research_notes):
                self.log.append(
                    TASK_STUCK,
                    {"task_id": task.id, "attempt": attempt, "reason": REASON_NO_CITATION},
                )
                return RoundResult(
                    stuck=True, reason=REASON_NO_CITATION, attempts=attempt, log_tail=tail
                )

            self.log.append(
                ROUND_RED,
                {
                    "task_id": task.id,
                    "attempt": attempt,
                    "commit_sha": result.commit_sha,
                    "log_tail_lines": len(tail.splitlines()),
                },
            )
            return RoundResult(reason=REASON_CITED, attempts=attempt, log_tail=tail)

        raise AssertionError("Both attempts must return")
