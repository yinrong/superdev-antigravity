"""Antigravity lifecycle hook adapter (`python -m superdev_agy.agy_hooks <Event>`).

Implements Antigravity's JSON stdin/stdout hook contract (camelCase payloads):
- SessionStart: injects concise project control card (mode, intake, council, UFB, rules, KB).
- PreToolUse: enforces role/task file boundaries, manager commit ban, and strict-mode test protection.
- PostToolUse: validates .superdev/*.yml writes and records diagnostics for PreInvocation.
- PreInvocation: surfaces pending contract errors once without spamming.
- PostInvocation: no-op ({}).
- Stop: enforces fast deterministic strict-mode checks with terminationReason + max_stop_retries guards.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

from superdev_agy import events as ev
from superdev_agy.beta import BetaLedger
from superdev_agy.check import check_project
from superdev_agy.council import CouncilRegistry
from superdev_agy.evidence import verify_evidence
from superdev_agy.gate import GatePipeline
from superdev_agy.intake import IntakeLedger
from superdev_agy.ledger import atomic_write, find_superdev_dir, load_plan
from superdev_agy.principles import PrinciplesRegistry
from superdev_agy.research import KnowledgeBase
from superdev_agy.reviewer import _is_test_path
from superdev_agy.rules import RulesRegistry
from superdev_agy.switch import is_superdev_enabled
from superdev_agy.ufb import UfbLedger

DEFAULT_MAX_STOP_RETRIES = 2
_GIT_OPTS_WITH_VALUE = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace"})
_DELETE_CMD_RE = re.compile(r"\b(?:rm|del|erase|remove-item|ri|unlink)\b|git\s+rm\b", re.IGNORECASE)


def _read_payload() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw or not raw.strip():
        return {}
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def _resolve_superdev_dir(payload: dict[str, Any]) -> tuple[Path, Path] | None:
    candidates: list[str] = []
    if payload.get("cwd"):
        candidates.append(str(payload["cwd"]))
    ws = payload.get("workspacePaths")
    if isinstance(ws, list):
        candidates.extend(str(p) for p in ws if p)
    if not candidates:
        candidates.append(os.getcwd())
    for c in candidates:
        sd = find_superdev_dir(c)
        if sd is not None and (sd / "plan.yml").is_file():
            return sd.parent, sd
    return None


def _rel_posix(path_str: str, repo_root: Path) -> str | None:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.is_absolute():
        p = repo_root / p
    try:
        return p.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return None


def _is_git_commit_or_push(cmdline: str) -> bool:
    tokens = cmdline.lower().split()
    for i, tok in enumerate(tokens):
        if tok not in ("git", "git.exe"):
            continue
        j = i + 1
        while j < len(tokens):
            word = tokens[j]
            if word in _GIT_OPTS_WITH_VALUE:
                j += 2
                continue
            if word.startswith("-"):
                j += 1
                continue
            if word in ("commit", "push"):
                return True
            break
    return False


def _extract_target_path(args: dict[str, Any]) -> str:
    for key in ("Path", "path", "TargetFile", "targetFile", "file"):
        if args.get(key):
            return str(args[key])
    return ""


def _extract_command(args: dict[str, Any]) -> str:
    for key in ("CommandLine", "commandLine", "command", "cmd"):
        if args.get(key):
            return str(args[key])
    return ""


def _runtime_path(sd_dir: Path, name: str) -> Path:
    return sd_dir / ".runtime" / name


def _load_json_dict(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}


def handle_session_start(payload: dict[str, Any]) -> dict[str, Any]:
    resolved = _resolve_superdev_dir(payload)
    if resolved is None:
        return {}
    repo_root, sd_dir = resolved
    enabled, _ = is_superdev_enabled(repo_root)
    if not enabled:
        return {}
    plan = load_plan(sd_dir / "plan.yml")
    unclassified = IntakeLedger(sd_dir / "intake.yml").unclassified()
    roles = CouncilRegistry(sd_dir).load_roles()
    open_ufbs = UfbLedger(sd_dir / "ufb.yml").open_without_test(repo_root)
    rules = RulesRegistry(sd_dir / "rules.yml").load()
    fps = PrinciplesRegistry(sd_dir / "principles.yml").load()
    kb = KnowledgeBase(sd_dir / "kb.yml")
    ready_tasks = [t.id for t in plan.tasks if t.status == "ready"]

    lines = [
        f"[superdev-antigravity] Project `{plan.project}` | mode=`{plan.mode}` | switch=on",
        f"- Unclassified intake: {len(unclassified)}"
        + (f" ({', '.join(i.id for i in unclassified[:5])})" if unclassified else ""),
        f"- Ready tasks: {len(ready_tasks)}"
        + (f" ({', '.join(ready_tasks[:6])})" if ready_tasks else ""),
        f"- Permanent Review Council: {len(roles)} role(s)"
        + (f" ({', '.join(r.id for r in roles)})" if roles else ""),
        f"- Open UFBs needing tests: {len(open_ufbs)}"
        + (f" ({', '.join(u.id for u in open_ufbs[:5])})" if open_ufbs else ""),
        f"- Permanent rules: {len(rules)} (`AGENTS.md` SSOT)",
    ]
    if fps:
        lines.append(
            f"- First principles: {len(fps)} ({', '.join(p.id for p in fps[:5])})"
        )
    pitfalls = kb.entries("pitfall")
    if pitfalls:
        lines.append("- Known pitfalls: " + "; ".join(f"{p['pattern']}" for p in pitfalls[:3]))
    beta_latest = BetaLedger(sd_dir).latest_round()
    if beta_latest is not None:
        can_adv, _ = BetaLedger(sd_dir).can_advance_next_phase()
        lines.append(
            f"- Feishu Beta: {beta_latest.id} ({beta_latest.version}) status=`{beta_latest.status}` "
            f"| next_phase={'UNLOCKED' if can_adv else 'LOCKED'}"
        )
    return {"injectSteps": [{"systemMessage": {"systemMessage": "\n".join(lines)}}]}


def handle_pre_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    resolved = _resolve_superdev_dir(payload)
    if resolved is None:
        return {"decision": "allow"}
    repo_root, sd_dir = resolved
    enabled, _ = is_superdev_enabled(repo_root)
    if not enabled:
        return {"decision": "allow"}
    plan = load_plan(sd_dir / "plan.yml")
    log = ev.EventLog(sd_dir / "events.jsonl")

    tc = payload.get("toolCall") or {}
    tool_name = str(tc.get("name") or "").lower()
    args = tc.get("args") or {}
    if not isinstance(args, dict):
        args = {}

    role = os.environ.get("SUPERDEV_ROLE", "").strip().lower()
    task_id = os.environ.get("SUPERDEV_TASK_ID", "").strip()

    if tool_name in ("write_file", "edit_file", "replace_file_content", "multi_replace_file_content"):
        target = _extract_target_path(args)
        rel = _rel_posix(target, repo_root)
        if target and rel is None:
            reason = f"Write blocked: target path {target!r} is outside project root {repo_root}"
            log.append(ev.HOOK_DENIED, {"tool": tool_name, "target": target, "reason": reason})
            return {"decision": "deny", "reason": reason}

        if rel is not None and role == "manager":
            if not (rel.startswith(".superdev/") or rel.startswith("docs/")):
                reason = f"Manager role may only write .superdev/ or docs/, blocked: {rel}"
                log.append(ev.HOOK_DENIED, {"tool": tool_name, "target": rel, "reason": reason})
                return {"decision": "deny", "reason": reason}

        if rel is not None and task_id:
            task = next((t for t in plan.tasks if t.id == task_id), None)
            if task is not None and task.files:
                allowed = {f.replace("\\", "/") for f in task.files}
                if not rel.startswith(".superdev/") and rel not in allowed:
                    reason = f"Task {task_id} may only modify declared files {sorted(allowed)}, blocked: {rel}"
                    log.append(ev.HOOK_DENIED, {"tool": tool_name, "target": rel, "reason": reason})
                    return {"decision": "deny", "reason": reason}

    if tool_name == "run_command":
        cmdline = _extract_command(args)
        if role == "manager" and _is_git_commit_or_push(cmdline):
            reason = "Manager role may not run git commit or git push"
            log.append(ev.HOOK_DENIED, {"tool": tool_name, "command": cmdline, "reason": reason})
            return {"decision": "deny", "reason": reason}

        if plan.mode == "strict" and _DELETE_CMD_RE.search(cmdline):
            for tok in cmdline.split():
                clean_tok = tok.strip("\"'`;")
                if _is_test_path(clean_tok):
                    reason = f"Strict mode forbids deleting test files via shell: {clean_tok}"
                    log.append(ev.HOOK_DENIED, {"tool": tool_name, "command": cmdline, "reason": reason})
                    return {"decision": "deny", "reason": reason}

    return {"decision": "allow"}


def handle_post_tool_use(payload: dict[str, Any]) -> dict[str, Any]:
    resolved = _resolve_superdev_dir(payload)
    if resolved is None:
        return {}
    repo_root, sd_dir = resolved
    enabled, _ = is_superdev_enabled(repo_root)
    if not enabled:
        return {}
    tc = payload.get("toolCall") or {}
    tool_name = str(tc.get("name") or "").lower()
    args = tc.get("args") or {}
    if not isinstance(args, dict):
        return {}
    if tool_name in ("write_file", "edit_file", "replace_file_content", "multi_replace_file_content"):
        rel = _rel_posix(_extract_target_path(args), repo_root)
        if rel and rel.startswith(".superdev/") and rel.endswith(".yml"):
            problems = check_project(repo_root)
            diag_path = _runtime_path(sd_dir, "last_check.json")
            diag_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(
                diag_path,
                json.dumps({"problems": problems, "acknowledged": False}, ensure_ascii=False),
            )
    return {}


def handle_pre_invocation(payload: dict[str, Any]) -> dict[str, Any]:
    resolved = _resolve_superdev_dir(payload)
    if resolved is None:
        return {}
    repo_root, sd_dir = resolved
    enabled, _ = is_superdev_enabled(repo_root)
    if not enabled:
        return {}
    diag_path = _runtime_path(sd_dir, "last_check.json")
    data = _load_json_dict(diag_path)
    problems = data.get("problems") or []
    if problems and not data.get("acknowledged", False):
        data["acknowledged"] = True
        atomic_write(diag_path, json.dumps(data, ensure_ascii=False))
        msg = "[superdev-antigravity] Ledger check detected issue(s):\n" + "\n".join(
            f"- {p}" for p in problems[:8]
        )
        return {"injectSteps": [{"systemMessage": {"systemMessage": msg}}]}
    return {}


def handle_post_invocation(_payload: dict[str, Any]) -> dict[str, Any]:
    return {}


def handle_stop(payload: dict[str, Any]) -> dict[str, Any]:
    resolved = _resolve_superdev_dir(payload)
    if resolved is None:
        return {"decision": "allow"}
    repo_root, sd_dir = resolved
    enabled, _ = is_superdev_enabled(repo_root)
    if not enabled:
        return {"decision": "allow"}

    term_reason = str(payload.get("terminationReason") or "NO_TOOL_CALL")
    if term_reason != "NO_TOOL_CALL":
        return {"decision": "allow"}

    conv_id = str(payload.get("conversationId") or "default")
    continuation_active = bool(payload.get("continuationActive", False))
    max_retries = int(os.environ.get("SUPERDEV_MAX_STOP_RETRIES", str(DEFAULT_MAX_STOP_RETRIES)))

    state_path = _runtime_path(sd_dir, "stop_state.json")
    state = _load_json_dict(state_path)
    retries = int(state.get(conv_id, 0)) if continuation_active else 0
    if continuation_active and retries >= max_retries:
        return {"decision": "allow"}

    plan = load_plan(sd_dir / "plan.yml")
    log = ev.EventLog(sd_dir / "events.jsonl")
    beta_latest = BetaLedger(sd_dir).latest_round()

    # Clean idle pause while waiting for the human beta reply on Feishu (never poll/sleep inside Stop)
    if beta_latest is not None and beta_latest.status == "awaiting_feedback":
        return {"decision": "allow"}

    blockers: list[str] = []
    ok_chain, bad_pos = log.verify()
    if not ok_chain:
        blockers.append(f"Event log hash chain broken at event {bad_pos}")

    if plan.mode == "strict":
        if beta_latest is not None and beta_latest.status == "feedback_received":
            pending_fb = ", ".join(beta_latest.unreflected_feedback_ids()) or "pending"
            blockers.append(
                f"Beta round {beta_latest.id} has unreflected human feedback ({pending_fb}): "
                "run Track A reflection (`superdev-agy beta reflect`) + Track B fix, then re-send beta"
            )
        elif beta_latest is not None and beta_latest.status == "evolving":
            blockers.append(
                f"Beta round {beta_latest.id} is still evolving: finish fixes, re-run gate + council, "
                "and re-send updated beta via Feishu (`superdev-agy beta send`)"
            )

        problems = check_project(repo_root)
        for p in problems:
            blockers.append(f"Contract check: {p}")

        open_ufbs = UfbLedger(sd_dir / "ufb.yml").open_without_test(repo_root)
        if open_ufbs:
            blockers.append(
                "Open UFB item(s) missing automated test_ref: "
                + ", ".join(u.id for u in open_ufbs)
            )

        if GatePipeline.config_exists(repo_root):
            ok_gate, gate_msg = verify_evidence(repo_root)
            if not ok_gate:
                blockers.append(f"Quality gate: {gate_msg}")

        council_status = CouncilRegistry(sd_dir).evaluate_freshness(repo_root)
        if not council_status.ok:
            blockers.append(f"Permanent Review Council: {council_status.reason}")

    if not blockers:
        if conv_id in state:
            state[conv_id] = 0
            state_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(state_path, json.dumps(state, ensure_ascii=False))
        return {"decision": "allow"}

    state[conv_id] = retries + 1
    state_path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(state_path, json.dumps(state, ensure_ascii=False))
    log.append(ev.HOOK_STOP_BLOCKED, {"conversation_id": conv_id, "blockers": blockers})

    reason = (
        "[superdev-antigravity Stop Gate] Resolve these blockers before completing:\n"
        + "\n".join(f"{i}. {b}" for i, b in enumerate(blockers, 1))
    )
    return {"decision": "continue", "reason": reason}


_HANDLERS = {
    "sessionstart": handle_session_start,
    "pretooluse": handle_pre_tool_use,
    "posttooluse": handle_post_tool_use,
    "preinvocation": handle_pre_invocation,
    "postinvocation": handle_post_invocation,
    "stop": handle_stop,
}


def dispatch(event_name: str, payload: dict[str, Any]) -> dict[str, Any]:
    key = event_name.strip().lower()
    handler = _HANDLERS.get(key)
    if handler is None:
        raise ValueError(f"Unknown Antigravity hook event: {event_name!r}")
    return handler(payload)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("Usage: python -m superdev_agy.agy_hooks <EventName>", file=sys.stderr)
        return 2
    event_name = args[0]
    payload = _read_payload()
    try:
        out = dispatch(event_name, payload)
    except Exception as exc:
        # Fail-safe: never crash Antigravity with non-JSON stdout
        if event_name.strip().lower() in ("pretooluse", "stop"):
            out = {"decision": "allow", "reason": f"hook error fallback: {exc}"}
        else:
            out = {}
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
