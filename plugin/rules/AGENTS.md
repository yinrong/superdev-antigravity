# Superdev for Antigravity Contract

When `.superdev/plan.yml` exists in the workspace, follow this deterministic workflow across every turn and subagent session:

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
