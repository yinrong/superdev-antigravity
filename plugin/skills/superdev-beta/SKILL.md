---
name: superdev-beta
description: Deliver beta builds via Feishu with a 3-part brief, pause cleanly awaiting human feedback, and on every piece of feedback distill first-principles auto-checks (Track A) plus defect fixes and AI-caught verification logs (Track B) before re-sending.
---

# Superdev Feishu Beta & First-Principles Self-Evolution Loop

Use this skill at the end of every iteration before advancing to the next milestone.

## Core Principles

1. **First-Principles Auto-Check Evolution**: Every human beta friction reveals a missing invariant in our automated verification. Distill or revise the irreducible root principle in `.superdev/principles.yml` (prefer revising/tightening existing principles over adding slogans) and bind it to a real automated check (`test:`, `gate:`, `council:`, `rule:`, `workflow:`) before sending the next beta.
2. **Honest AI Self-Check Reporting (No Fake Bugs)**: Record any issues proactively caught and fixed by automated checks before delivery (`superdev-agy beta ai-caught ...`). Never fabricate trivial bugs: if all automated checks passed with zero new defects, report `0` honestly alongside the checks that ran.

## Workflow

1. **Verify Pre-Beta Readiness & Record Any AI-Caught Issues**:
   - Run `superdev-agy gate run` and `workflows/superdev_council_workflow.py` so gates, UFBs, principles, and permanent Review Council verdicts are fresh and 100% green.
   - Whenever automated tests, gates, or council reviewers catch and fix a new defect before human testing, record it with verified evidence:
     ```bash
     superdev-agy beta ai-caught --title "<issue>" --caught-by "<gate|council|test>" --fix-summary "<what fixed it>" --fix-ref "test:<path>"
     ```
2. **Send Concise Feishu Beta Notice + Persist 3-Part Delivery Brief**:
   ```bash
   superdev-agy beta send --iteration <iter> --version <vX.Y.Z> --summary "<one-sentence gist>" --change "<detail 1>" --change "<detail 2>" --preview-url "<url>"
   ```
   - Keeps the Feishu ping within `<=5 lines`, `<=150 chars` (with a compact 1-line digest when applicable) while writing the full 3-part brief to `.superdev/beta_briefs/<round_id>.md` (and printing it via `superdev-agy beta brief`):
     1. Revised project iteration first principles & automated checks
     2. Concrete changes shipped
     3. AI-caught & self-fixed new issues (or honest `0` + list of executed checks)
   - Blocks duplicate sends while `awaiting_feedback`; `Stop` hook allows clean idle pause while `can_advance_next_phase` remains `False`.
3. **Receive Feedback (`poll`, `history`, `fetch-media`, or `receive`)**:
   ```bash
   superdev-agy beta poll
   # inspect recent messages (including post rich-text & image keys) purely via FEISHU_* env vars:
   superdev-agy beta history --limit 10
   # download a user-sent screenshot from Feishu without any local MCP/CLI dependency:
   superdev-agy beta fetch-media <message_id> <image_key> .tmp/feishu_shot.png
   # or record directly when user replied in chat:
   superdev-agy beta receive "<user reply>"
   ```
   - Unambiguous approvals (`通过`, `ok`, `lgtm`) mark the round `approved` and unlock the next phase.
   - Any objection or feedback transitions to `feedback_received` and auto-registers Intake + UFB items.
4. **Dual-Track First-Principles Evolution & Repair (Track A + Track B)**:
   - **Track A (First-Principles Auto-Check + Process Upgrade)**: invoke `workflows/superdev_beta_reflection_workflow.py` via `run_workflow` to distill the first principle and lightest upgrade (`test_or_gate` > `rule_or_checklist` > `workflow_or_node` > `new_role`). Persist the real `upgrade_ref` on disk, then record:
     ```bash
     superdev-agy beta reflect --human-cost <cost> --why-missed "<root cause>" --upgrade-kind <kind> --upgrade-ref "<verified_ref>" --principle-title "<short title>" --principle-axiom "<irreducible invariant>" --auto-check "<automated check added>"
     ```
   - **Track B (Fix + Zero-Backdoor UFB Test)**: fix the issue, link a real regression test (`superdev-agy ufb link UFB-XX <test>`), record any AI-caught self-fixes, re-run `gate run` + `superdev_council_workflow.py`, and re-send the updated beta (`superdev-agy beta send ...`).
5. **Unlock Next Phase Only After Approval**:
   - Confirm `superdev-agy beta can-advance` exits `0` before moving to the next iteration.
