"""Antigravity native `run_workflow` script: dispatches disjoint ready tasks in parallel, then gates.

Uses Python standard library only so it runs cleanly inside Antigravity's `python3`
workflow runner and delegates ledger/gate operations to `superdev-agy`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

_repo_root = Path(args.get("repo_root") or (WORKSPACES[0] if WORKSPACES else ".")).resolve()

WORKER_SCHEMA = {
    "type": "object",
    "properties": {
        "task_id": {"type": "string"},
        "status": {"type": "string", "enum": ["implemented", "blocked"]},
        "files_touched": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["task_id", "status", "files_touched", "summary"],
}


def _find_cli_prefix() -> list[str]:
    if args.get("superdev_bin"):
        return [str(args["superdev_bin"])]
    cli = shutil.which("superdev-agy")
    if cli:
        return [cli]
    py = args.get("python") or shutil.which("python") or sys.executable
    return [py, "-m", "superdev_agy.cli"]


def _run_cli(*cli_args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    cmd = _find_cli_prefix() + list(cli_args)
    proc = subprocess.run(
        cmd,
        cwd=str(_repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"CLI failed ({' '.join(cmd)}): {proc.stderr or proc.stdout}")
    return proc


phase("Validate Ledger & Select Disjoint Ready Tasks")
_run_cli("check", str(_repo_root / ".superdev" / "plan.yml"))
state = json.loads(_run_cli("status", str(_repo_root), "--json").stdout)
ready_tasks = state.get("ready_tasks") or []
max_workers = int(state.get("max_workers") or 4)
batch = ready_tasks[:max_workers]
kb_ctx = state.get("kb_medium") or "(none)"
model_override = args.get("model") or "inherit"

log(f"Ready tasks={len(ready_tasks)}, dispatching batch={len(batch)}")

if batch:
    phase("Execute Parallel Workers")

    def _worker_prompt(task: dict) -> str:
        return (
            f"Implement superdev task `{task['id']}`: {task['title']}\n"
            f"Repository root: {_repo_root}\n"
            f"Owned files ONLY: {task.get('files', [])}\n"
            f"Research hints: {task.get('research', [])}\n"
            f"KnowledgeBase notes:\n{kb_ctx}\n\n"
            "Do not edit files outside your owned list. Run tests locally, then return via finish."
        )

    results = await parallel(
        batch,
        lambda t: agent(
            prompt=_worker_prompt(t),
            schema=WORKER_SCHEMA,
            role=f"Worker {t['id']}",
            workspace="share",
            model=model_override,
        ),
    )
    for res in results:
        log(f"[{res.get('status')}] {res.get('task_id')}: {res.get('summary')}")

phase("Run Quality Gate")
gate_proc = _run_cli("gate", "--project", str(_repo_root), "run", check=False)
gate_green = gate_proc.returncode == 0
log(f"Gate green={gate_green} output={gate_proc.stdout.strip()}")
print(json.dumps({"dispatched": [t["id"] for t in batch], "gate_green": gate_green}))
