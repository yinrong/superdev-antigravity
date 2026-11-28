---
name: superdev-beta
description: Deliver beta builds via Feishu, pause cleanly awaiting human feedback, and on every piece of feedback execute Track A (zero-bother process self-evolution) + Track B (defect fix & regression test) before re-sending or advancing.
---

# Superdev Feishu Beta & Zero-Bother Evolution Loop

Use this skill at the end of every iteration before advancing to the next milestone.

## The Core Principle

Every time a beta tester has to read extra words, take an extra action, send an extra reply, or think through something we should have caught, **our pre-beta process failed**. Never just patch the code: upgrade the process so that class of friction cannot recur.

## Workflow

1. **Verify Pre-Beta Readiness (Strict Mode)**:
   - Run `superdev-agy gate run` and `workflows/superdev_council_workflow.py` so gates, UFBs, and permanent Review Council verdicts are fresh and 100% green.
2. **Send Concise Feishu Beta Notice**:
   ```bash
   superdev-agy beta send --iteration <iter> --version <vX.Y.Z> --summary "<one-sentence gist>" --preview-url "<url>"
   ```
   - Enforces <=5 lines, <=150 chars, zero stack traces, and blocks duplicate sends while `awaiting_feedback`.
   - `Stop` hook allows clean idle pause while `can_advance_next_phase` remains `False`.
3. **Receive Feedback (`poll` or `receive`)**:
   ```bash
   superdev-agy beta poll
   # or record directly when user replied in chat:
   superdev-agy beta receive "<user reply>"
   ```
   - Unambiguous approvals (`通过`, `ok`, `lgtm`) mark the round `approved` and unlock the next phase.
   - Any objection or feedback transitions to `feedback_received` and auto-registers Intake + UFB items.
4. **Dual-Track Evolution & Repair (Track A + Track B)**:
   - **Track A (Zero-Bother Process Upgrade)**: invoke `workflows/superdev_beta_reflection_workflow.py` via `run_workflow` to diagnose `human_cost` (`extra_read`, `extra_action`, `extra_reply`, `extra_thinking`) and apply the lightest effective upgrade (`test_or_gate` > `rule_or_checklist` > `workflow_or_node` > `new_role`). Persist the real `upgrade_ref` on disk, then record:
     ```bash
     superdev-agy beta reflect --human-cost <cost> --why-missed "<root cause>" --upgrade-kind <kind> --upgrade-ref "<verified_ref>"
     ```
   - **Track B (Fix + Zero-Backdoor UFB Test)**: fix the issue, link a real regression test (`superdev-agy ufb link UFB-XX <test>`), re-run `gate run` + `superdev_council_workflow.py`, and re-send the updated beta (`superdev-agy beta send ...`).
5. **Unlock Next Phase Only After Approval**:
   - Confirm `superdev-agy beta can-advance` exits `0` before moving to the next iteration.
