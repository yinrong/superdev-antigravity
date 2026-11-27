"""Antigravity native `run_workflow` script: executes all permanent Review Council roles in parallel.

Uses Python standard library only so it runs cleanly inside Antigravity's `python3`
workflow runner regardless of whether third-party packages like PyYAML are installed
into the runner's own interpreter, delegating YAML/ledger operations to `superdev-agy`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

_repo_root = Path(args.get("repo_root") or (WORKSPACES[0] if WORKSPACES else ".")).resolve()

VERDICT_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["PASS", "FAIL"]},
        "summary": {"type": "string"},
        "evidence": {"type": "array", "items": {"type": "string"}},
        "blocking_issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["verdict", "summary", "evidence", "blocking_issues"],
}


def _find_cli_prefix() -> list[str]:
    if args.get("superdev_bin"):
        return [str(args["superdev_bin"])]
    cli = shutil.which("superdev-agy")
    if cli:
        return [cli]
    py = args.get("python") or shutil.which("python") or sys.executable
    return [py, "-m", "superdev_agy.cli"]


def _run_cli(*cli_args: str) -> str:
    cmd = _find_cli_prefix() + list(cli_args)
    proc = subprocess.run(
        cmd,
        cwd=str(_repo_root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        raise RuntimeError(f"CLI failed ({' '.join(cmd)}): {proc.stderr or proc.stdout}")
    return proc.stdout


phase("Load Permanent Review Council")
exported = json.loads(_run_cli("council", "--project", str(_repo_root), "export"))
roles = exported.get("roles") or []
only_roles = set(args.get("roles") or [])
if only_roles:
    roles = [r for r in roles if r["id"] in only_roles]

fp = str(exported["fingerprint"])
model_override = args.get("model")

log(f"Project={exported['project']} mode={exported['mode']} fingerprint={fp[:12]} roles={len(roles)}")

if not roles:
    log("No council roles configured in .superdev/council.yml.")
    print(json.dumps({"ok": True, "fingerprint": fp, "roles": 0}))
else:
    phase("Parallel Council Audit")

    def _build_prompt(role: dict) -> str:
        arts = ", ".join(role.get("required_artifacts") or []) or "none"
        return (
            f"You are permanent Review Council role `{role['id']}` ({role['title']}).\n"
            f"Veto power: {role.get('veto', False)}. Workspace root: {_repo_root}\n"
            f"Tree fingerprint: {fp}\n"
            f"Required artifacts to inspect if listed: {arts}\n\n"
            f"Charter & Audit Instructions:\n{role['prompt']}\n\n"
            "Inspect actual files in the workspace using read_file before deciding. "
            "Do NOT fabricate file contents or test results. Return your JSON verdict via finish."
        )

    raw_results = await parallel(
        roles,
        lambda r: agent(
            prompt=_build_prompt(r),
            schema=VERDICT_SCHEMA,
            role=r["title"],
            workspace="inherit",
            model=(model_override or r.get("model_tier") or "inherit"),
        ),
    )

    verdicts = []
    for role, res in zip(roles, raw_results):
        rv = {
            "role_id": role["id"],
            "verdict": str(res.get("verdict") or "FAIL").upper(),
            "summary": str(res.get("summary") or ""),
            "evidence": [str(x) for x in (res.get("evidence") or [])],
            "blocking_issues": [str(x) for x in (res.get("blocking_issues") or [])],
        }
        verdicts.append(rv)
        log(f"[{rv['verdict']}] {rv['role_id']}: {rv['summary']}")

    phase("Persist Verified Council Run")
    runtime_dir = _repo_root / ".superdev" / ".runtime"
    runtime_dir.mkdir(parents=True, exist_ok=True)
    verdicts_file = runtime_dir / "workflow_verdicts.json"
    verdicts_file.write_text(json.dumps(verdicts, indent=2, ensure_ascii=False), encoding="utf-8")

    rec = json.loads(
        _run_cli("council", "--project", str(_repo_root), "record", str(verdicts_file), "--json")
    )
    log(f"Recorded run_id={rec['run_id']} freshness_ok={rec['ok']} reason={rec['reason']}")
    print(json.dumps(rec, ensure_ascii=False))
