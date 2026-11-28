# Architecture: `superdev-antigravity`

## 1. Design Philosophy: Right-Sized Antigravity Boundaries

`superdev-antigravity` rejects fragile "background daemon inside `Stop` hook" workarounds. Instead, it separates **fast synchronous deterministic enforcement** from **asynchronous parallel AI execution**:

- **Antigravity Hooks (`hooks.json` -> `superdev_agy.agy_hooks`)** act strictly as a **fast (< 20s) deterministic gatekeeper**:
  - `SessionStart`: injects a concise state card (mode, pending intake, ready tasks, permanent council roles, open UFBs, active rules, KB pitfalls).
  - `PreToolUse`: enforces role file boundaries (`SUPERDEV_ROLE=manager` or `SUPERDEV_TASK_ID=...`), blocks `git commit`/`git push` in manager mode, and blocks test-file deletion in `strict` mode.
  - `PostToolUse`: validates `.superdev/*.yml` immediately after edits and saves diagnostics for `PreInvocation`.
  - `PreInvocation`: surfaces pending contract errors once without spamming.
  - `Stop`: in `strict` mode, verifies hash-chain integrity, contract checks, 0 unclassified intake items, 0 testless open UFBs, fresh green `gate_receipt.json`, and fresh 100% PASS `council_runs/latest.json`. **Critical safety guards**: immediately allows stop if `terminationReason != "NO_TOOL_CALL"`, enforces `max_stop_retries` when `continuationActive` is true, and never runs polling loops.

- **Antigravity Native Orchestration (`run_workflow` + `swarm` + `browser` + `image-generator`)** performs the heavy parallel work inside the Antigravity runtime:
  - `workflows/superdev_dispatch_workflow.py` fans out disjoint ready tasks via `parallel()` + `agent(workspace="share", ...)`, then enforces `GatePipeline` + `Reviewer` + `Evidence`.
  - `workflows/superdev_council_workflow.py` fans out every permanent role in `.superdev/council.yml` via `parallel()` + `agent(..., schema=VERDICT_SCHEMA)` and persists a fingerprint-bound `CouncilRun`.

---

## 2. Information Flow & Freshness Dataflow

```
User message / feedback
  │
  ▼
[intake.capture] (.superdev/intake.yml: IN-001, status=captured)
  │
  ▼
[clarify] (if vague/short -> 1 question w/ options)
  │
  ▼
[intake.classify_and_embed]
  ├──► task         ──► .superdev/plan.yml (Task T-xx)
  ├──► council_role ──► .superdev/council.yml (Permanent role w/ veto & artifacts)
  ├──► rule         ──► .superdev/rules.yml ──► synced fenced block in AGENTS.md
  ├──► ufb          ──► .superdev/ufb.yml (UFB-XX, requires non-backdoor test_ref)
  └──► spec_change  ──► docs/ reference recorded in intake ledger

Workspace edits (src/, tests/, etc.)
  │
  ▼
[compute_tree_fingerprint] ──► SHA-256 of HEAD + clean source diff + untracked files
  │                              (invalidates stale GateReceipt & stale CouncilRun)
  ▼
[GatePipeline + Evidence] ──► .superdev/gate_receipt.json (fingerprint + backdoor scan)
  │
  ▼
[CouncilWorkflow]         ──► .superdev/council_runs/latest.json (fingerprint + verdicts)
  │
  ▼
[Stop Hook (strict mode)] ──► Checks all 6 invariants match current fingerprint -> allow / continue
```

---

## 3. Feishu Beta Delivery & Zero-Bother Self-Evolution Loop

```
Gate PASS + Council PASS
  │
  ▼
[superdev-agy beta send] (<=5 lines, <=150 chars) ──► status=awaiting_feedback
  │                                                      (Stop=allow; next phase LOCKED)
  ▼
[poll / receive]
  ├──► unambiguous approval ("通过", "lgtm") ──► status=approved (next phase UNLOCKED)
  └──► human feedback / friction ──► status=feedback_received (auto Intake + UFB-XX)
         │
         ├──► Track A (Zero-Bother Reflection):
         │      diagnose human_cost + why_missed -> upgrade lightest layer
         │      (test_or_gate > rule_or_checklist > workflow_or_node > new_role)
         │      + verify upgrade_ref exists -> distill into kb.yml -> status=evolving
         │
         └──► Track B (Defect Fix & Regression):
                fix code + link non-backdoor UFB test + re-run gate & council
                  │
                  └──► Re-send Beta Round N+1 via Feishu
```

---

## 4. Explore Mode vs Strict Mode

| Dimension | `explore` mode (0->1 prototyping) | `strict` mode (hardening & shipping) |
|---|---|---|
| Information flow (`intake` + `ufb`) | Captured & tracked | Captured, tracked, AND unclassified items block `Stop` |
| Permanent Review Council | Advisory | Fresh 100% PASS for all required roles matching `tree_fingerprint` required at `Stop` |
| Gate receipt & zero-backdoor check | Optional | Fresh green `gate_receipt.json` matching `tree_fingerprint` required at `Stop` |
| File ownership & test-deletion lock | Soft warnings | Hard `PreToolUse` block + red-green rollback |
