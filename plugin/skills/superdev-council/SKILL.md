---
name: superdev-council
description: Execute all permanent Review Council roles defined in `.superdev/council.yml` in parallel using Antigravity `run_workflow` and persist fingerprint-bound verdicts.
---

# Superdev Permanent Review Council

Use this skill before completing any `strict` iteration or shipping any release candidate.

## Workflow

1. **Ensure gates & artifacts are fresh first**:
   ```bash
   superdev-agy gate run
   ```
   Any file edit invalidates prior gate and council receipts via `tree_fingerprint`.
2. **Invoke Antigravity `run_workflow`**:
   - ScriptPath: `workflows/superdev_council_workflow.py` (resolve relative to workspace root).
   - Args: `{"repo_root": "<workspace_root>", "model": "flash"}` (or `"inherit"` for deep architecture audits).
3. **Inspect verdict status**:
   ```bash
   superdev-agy council status
   ```
   - If any role outputs `FAIL`, resolve every blocking issue, update UFB/tests if needed, re-run `superdev-agy gate run`, and re-run the council workflow until `ok=True`.
