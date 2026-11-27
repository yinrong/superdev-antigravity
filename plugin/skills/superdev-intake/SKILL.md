---
name: superdev-intake
description: Capture, clarify, classify, and embed user requirements, permanent rules, review roles, and UFB bug reports into `.superdev/` so nothing is forgotten in future iterations.
---

# Superdev Information Flow (`intake -> clarify -> classify -> embed`)

Use this skill whenever the user introduces a requirement, reports a bug, defines a process rule, or requests a new review perspective.

## Workflow

1. **Capture immediately**:
   ```bash
   superdev-agy intake add "<raw user instruction>" --source user
   ```
2. **Clarify ambiguity (one question at a time)**:
   - Run `superdev-agy clarify "<text>"`. If vague terms or under-specified goals appear, ask the user once with concise options and pass `--answer "<choice>"`.
3. **Classify & embed into the durable SSOT**:
   - `task`: `superdev-agy intake classify <IN-id> task --kwargs '{"id":"T-01","files":["..."],"size":"small"}'`
   - `council_role`: `superdev-agy intake classify <IN-id> council_role --kwargs '{"id":"...","title":"...","veto":true}'`
   - `rule`: `superdev-agy intake classify <IN-id> rule --kwargs '{"id":"R-01","title":"...","severity":"must"}'` (automatically syncs `AGENTS.md`)
   - `ufb`: `superdev-agy intake classify <IN-id> ufb --kwargs '{"title":"...","repro_steps":"..."}'`
   - `spec_change`: `superdev-agy intake classify <IN-id> spec_change --kwargs '{"doc_path":"docs/REQUIREMENTS.md"}'`
4. **Verify**:
   - Run `superdev-agy check .superdev/plan.yml` to confirm zero unclassified intake items in `strict` mode.
