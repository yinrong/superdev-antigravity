"""Antigravity native `run_workflow` script: dual-track reflection & repair planning on Feishu beta feedback.

Uses Python standard library only so it executes reliably inside Antigravity's `python3`
runner and delegates ledger queries to `superdev-agy beta status --json`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

_repo_root = Path(args.get("repo_root") or (WORKSPACES[0] if WORKSPACES else ".")).resolve()

REFLECTION_SCHEMA = {
    "type": "object",
    "properties": {
        "human_cost": {
            "type": "string",
            "enum": ["extra_read", "extra_action", "extra_reply", "extra_thinking"],
        },
        "why_missed": {"type": "string"},
        "first_principle_action": {
            "type": "string",
            "enum": ["add", "revise", "reinforce"],
        },
        "first_principle_id": {"type": "string"},
        "first_principle_title": {"type": "string"},
        "first_principle_axiom": {"type": "string"},
        "auto_check_spec": {"type": "string"},
        "upgrade_kind": {
            "type": "string",
            "enum": ["test_or_gate", "rule_or_checklist", "workflow_or_node", "new_role", "external_only"],
        },
        "proposed_upgrade_ref": {"type": "string"},
        "justification": {"type": "string"},
        "concrete_actions": {"type": "array", "items": {"type": "string"}},
        "methodology_note": {"type": "string"},
    },
    "required": [
        "human_cost",
        "why_missed",
        "first_principle_action",
        "first_principle_id",
        "first_principle_title",
        "first_principle_axiom",
        "auto_check_spec",
        "upgrade_kind",
        "proposed_upgrade_ref",
        "justification",
        "concrete_actions",
        "methodology_note",
    ],
}

REGRESSION_SCHEMA = {
    "type": "object",
    "properties": {
        "ufb_ids": {"type": "array", "items": {"type": "string"}},
        "test_files_to_add": {"type": "array", "items": {"type": "string"}},
        "fix_tasks": {"type": "array", "items": {"type": "string"}},
        "pre_beta_verification_steps": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["ufb_ids", "test_files_to_add", "fix_tasks", "pre_beta_verification_steps"],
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


phase("Inspect Active Feishu Beta Feedback")
beta_state = json.loads(_run_cli("beta", "--project", str(_repo_root), "status", "--json"))
latest = beta_state.get("latest") or {}
feedbacks = latest.get("feedbacks") or []
feedback_override = str(args.get("feedback_text") or "").strip()

if not feedbacks and not feedback_override:
    log("No pending beta feedback to reflect on.")
    print(json.dumps({"ok": True, "skipped": True, "reason": "no beta feedback"}))
else:
    fb_summary = feedback_override or "\n".join(
        f"- {f['id']} (ufb={f.get('ufb_id') or '-'}): {f['text']}" for f in feedbacks
    )
    model_tier = args.get("model") or "inherit"
    log(f"Round={latest.get('id', 'manual')} feedbacks={len(feedbacks)}")

    phase("Parallel Track-A Zero-Bother Reflection & Track-B Regression Plan")

    architect_prompt = (
        f"You are the Zero-Bother Process Evolution Architect for workspace {_repo_root}.\n"
        f"Human beta feedback received:\n{fb_summary}\n\n"
        "Inspect .superdev/principles.yml, .superdev/council.yml, .superdev/rules.yml, .superdev/gate.yml, and AGENTS.md via read_file.\n"
        "Using FIRST PRINCIPLES reasoning, determine:\n"
        "1. What extra reading, action, reply, or thinking this forced onto the human (`human_cost`).\n"
        "2. Why our pre-beta automated pipeline failed to catch this class of issue (`why_missed`).\n"
        "3. Which existing first principle in .superdev/principles.yml should be revised/reinforced (`first_principle_action`: add/revise/reinforce, `first_principle_id`), preferring revising/tightening existing principles over endlessly appending slogans, plus the irreducible root truth (`first_principle_axiom`) and the exact automated check (`auto_check_spec`) to embed before future human betas.\n"
        "4. The LIGHTEST effective permanent upgrade in strict priority order:\n"
        "   test_or_gate > rule_or_checklist > workflow_or_node > new_role > external_only.\n"
        "Only propose `new_role` if existing roles, rules, and tests genuinely cannot cover it, and justify why.\n"
        "Return strict JSON via finish."
    )

    planner_prompt = (
        f"You are the Beta Defect & Regression Planner for workspace {_repo_root}.\n"
        f"Human beta feedback received:\n{fb_summary}\n\n"
        "Inspect .superdev/ufb.yml, .superdev/plan.yml, and tests/ via read_file.\n"
        "Identify the exact UFB IDs, non-backdoor automated regression tests to add, fix tasks, "
        "and pre-beta verification commands needed before re-sending beta on Feishu.\n"
        "Return strict JSON via finish."
    )

    reflection_plan, regression_plan = await parallel(
        [0, 1],
        lambda idx: agent(
            prompt=architect_prompt if idx == 0 else planner_prompt,
            schema=REFLECTION_SCHEMA if idx == 0 else REGRESSION_SCHEMA,
            role="Zero-Bother Process Evolution Architect" if idx == 0 else "Beta Defect & Regression Planner",
            workspace="inherit",
            model=model_tier,
        ),
    )

    out = {
        "ok": True,
        "round_id": latest.get("id", ""),
        "track_a_reflection": reflection_plan,
        "track_b_regression": regression_plan,
    }
    log(
        f"Track-A proposed upgrade={reflection_plan.get('upgrade_kind')} "
        f"ref={reflection_plan.get('proposed_upgrade_ref')} cost={reflection_plan.get('human_cost')}"
    )
    print(json.dumps(out, ensure_ascii=False))
