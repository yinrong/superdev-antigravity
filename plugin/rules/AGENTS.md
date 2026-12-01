# Superdev for Antigravity Contract

## 0. Activation & Trigger Switch (Auto / Explicit Opt-In / Explicit Opt-Out)

- **Automatic default**: Software, product, and game development projects follow `superdev-antigravity` automatically (`explore` for 0->1 prototyping, `strict` for hardening and delivery). When the global plugin is already installed, initialize new repositories with `superdev-agy init . --mode explore --no-plugin`. Pure Q&A or non-code inquiries do not trigger project scaffolding.
- **Explicit opt-out**: If the user says `"不用 superdev"`, `"关闭 superdev"`, `"skip superdev"`, or `"no superdev"` in chat, or when `.superdev/disabled` exists, `SUPERDEV_DISABLED=1` / `SUPERDEV_ENABLED=0` is set, or global `default_enabled` is `false` (without `.superdev/enabled`), disable workflow and hook enforcement immediately.
- **Explicit opt-in**: If the user says `"用 superdev"` or `"use superdev"`, or when `.superdev/enabled` exists or `SUPERDEV_ENABLED=1` is set, enforce the workflow even when global default is off. Manage persistent switches with `superdev-agy switch on|off|auto|status`.

When `.superdev/plan.yml` exists in the workspace (and the switch is enabled), follow this deterministic workflow across every turn and subagent session:

1. **Capture & Embed Every User Requirement (`superdev-intake`)**
   - Record every new feature request, constraint, review role request, or bug report in `.superdev/intake.yml` via `superdev-agy intake add`.
   - Clarify vague terms one question at a time (`superdev-agy clarify`), then classify and embed (`superdev-agy intake classify`) into `plan.yml`, `council.yml`, `rules.yml` + `AGENTS.md`, `ufb.yml`, or `docs/`.
   - Never leave user instructions only in chat history.

2. **Respect Explore vs Strict Mode**
   - In `explore` mode (0->1 prototyping), iterate fast while keeping `intake` and `ufb` captured.
   - In `strict` mode (hardening & shipping), never skip `gate run`, `ufb` test links, or fresh `council` PASS verdicts.

3. **Zero-Backdoor & UFB Zero-Regression**
   - Every user-reported bug receives a monotonic `UFB-XX` entry in `.superdev/ufb.yml` and must link a real non-backdoor regression test before closing.
   - Never use `?debug=`, `bypass_auth`, or `skip_onboarding` backdoors in tests, and never delete existing test files.

4. **Permanent Review Council Over Ephemeral Subagents**
   - Register recurring reviewer roles in `.superdev/council.yml` instead of ad-hoc `define_subagent` definitions that disappear next session.
   - Run `workflows/superdev_council_workflow.py` via `run_workflow` after your final edit so verdicts match the current source tree fingerprint.

5. **Two-Red Research Discipline**
   - After two consecutive test failures on a task, stop guessing: roll back to the green baseline, consult `.superdev/kb.yml`, and cite concrete research findings before trying a new direction.

6. **Feishu Beta Delivery, First-Principles Auto-Check & 3-Part Brief (`superdev-beta`)**
   - After each iteration passes gate and Review Council, run `superdev-agy beta send --change ...` to send a concise Feishu notice (<=5 lines, <=150 chars), persist the full 3-part delivery brief to `.superdev/beta_briefs/<round_id>.md` (revised first principles, concrete changes, AI-caught & self-fixed issues with honest `0` allowed when clean), and wait cleanly (`awaiting_feedback`).
   - Next phase is locked (`superdev-agy beta can-advance`) until the human approves the beta.
   - Whenever beta feedback arrives, execute BOTH tracks before re-sending or closing:
     - **Track A (First-Principles Auto-Check & Zero-Bother Reflection)**: distill or revise the irreducible first principle and automated check in `.superdev/principles.yml` (synced to `AGENTS.md`), and permanently upgrade the lightest effective layer (`test_or_gate` > `rule_or_checklist` > `workflow_or_node` > `new_role`) with a verified `upgrade_ref` via `superdev-agy beta reflect`.
     - **Track B (Fix, AI Self-Check Log & Regression)**: fix the issue, link a non-backdoor `UFB-XX` test, record any real issues caught by automated checks (`superdev-agy beta ai-caught`), re-run `gate run` + `superdev_council_workflow.py`, and re-send the updated beta with its 3-part brief.

7. **Environment Portability & `deps/` Contract**
   - Every repository MUST document and script all external dependencies, system prerequisites, and brand-new environment setup under `deps/` (`deps/README.md`, `deps/manifest.json`, `deps/bootstrap.sh`, `deps/bootstrap.ps1`, and `deps/.env.example`).
   - Reusable standalone dependencies MUST be published as independent GitHub repositories and referenced from `deps/manifest.json`; project-specific or non-standalone helpers belong under `deps/<name>/`.
   - Never hardcode single-OS executable/font paths (e.g. `C:\Program Files\...`, `C:\Windows\Fonts\...`) or commit real secrets/PII into `deps/` (`deps/.env` is forbidden; only `deps/.env.example` variable names are allowed). Desktop-only verification (such as `windows-mcp`) MUST be OS-conditional with a cross-platform headless fallback on Linux/cloud environments.

8. **Git-Branch WIP Handoff & Universal Norm Placement**
   - Never create a `handoff/` directory anywhere in a repository, and never commit `HANDOFF.md` or `.superdev/HANDOFF.md` on `main` or `master`.
   - Unfinished work-in-progress and environment-migration checkpoints MUST live on a dedicated Git branch (e.g. `wip/<topic>` or `handoff/<milestone>`). Temporary handoff notes are permitted only on that WIP branch and MUST be removed before merging into `main` or `master`.
   - Universal engineering and workflow norms MUST be authored in `superdev-antigravity` (`plugin/rules/AGENTS.md` + enforceable checks in `superdev_agy/check.py`) rather than duplicated ad-hoc per project.


