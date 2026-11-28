# Project Engineering Rules

This repository dogfoods `superdev-antigravity` itself under `.superdev/`.

<!-- superdev-agy:rules:start -->
## Permanent Project Rules (Managed by superdev-agy)

- **[R-01] (MUST) Information Flow SSOT**: Capture every user requirement, feedback bug, or review constraint into .superdev/intake.yml and embed it before closing in strict mode.
- **[R-02] (MUST) Bounded Synchronous Hooks**: Hooks must stay fast and deterministic; never run polling loops inside Stop and always respect terminationReason and max_stop_retries.
- **[R-03] (MUST) Real Evidence Only**: Keep unit-mock results distinct from real-git/real-process/live-workflow acceptance and scan tests for backdoor bypasses.
- **[R-04] (MUST) Zero-Bother Beta Self-Evolution**: Every Feishu beta feedback item requires Track A process reflection (test_or_gate > rule_or_checklist > workflow_or_node > new_role with verified upgrade_ref) plus Track B fix & regression before re-release.

<!-- superdev-agy:rules:end -->
