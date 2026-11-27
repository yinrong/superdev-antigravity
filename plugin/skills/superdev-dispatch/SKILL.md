---
name: superdev-dispatch
description: Dispatch disjoint ready tasks from `.superdev/plan.yml` using Antigravity `run_workflow` or `swarm` workers while enforcing red-green rollback, two-red research, and quality gates.
---

# Superdev Antigravity Dispatch

Use this skill to execute tracked tasks in `.superdev/plan.yml` cleanly across isolated Antigravity workers.

## Workflow

1. **Validate the ledger first**:
   ```bash
   superdev-agy check .superdev/plan.yml
   ```
   Confirm parallel ready tasks have **disjoint `files` lists** and do not exceed module `max_workers`.
2. **Choose mode & execution path**:
   - If the user is doing 0->1 UI/art exploration, switch to `superdev-agy mode explore` and use direct edits + `browser` / `image-generator` tools.
   - In `strict` mode, dispatch ready tasks via Antigravity `run_workflow` using `workflows/superdev_dispatch_workflow.py` (or `swarm` with `workspace: "share"`).
3. **Red-green discipline & two-red research**:
   - Branch from the module's `last_green` commit; roll back on red (`git reset --hard <base>`).
   - After two consecutive reds, inject `.superdev/kb.yml`, write research findings, and split persistent failures with `repro:<case-id>`.
4. **Gate & refresh**:
   ```bash
   superdev-agy gate run
   superdev-agy round .superdev
   ```
