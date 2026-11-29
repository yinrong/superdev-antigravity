# Requirements Matrix: `superdev-antigravity`

`superdev-antigravity` combines **100% of `superdev`'s deterministic execution-reliability layer** with **missing requirements discovered in real-world interactive product development (such as 2D/2.5D Mahjong)** and **native Google Antigravity integration**.

---

## 1. Original `superdev` Core Requirements (Preserved & Generalized)

| ID | Requirement | Module | Upgrade in `superdev-antigravity` |
|---|---|---|---|
| REQ-CORE-01 | Git-versioned YAML task ledger (`plan.yml`, `status.yml`) with atomic writes & `bigdev` backward compatibility | `ledger.py` | Project-agnostic `.superdev/plan.yml` with `mode` (`explore`/`strict`) and configurable `owned_prefixes` |
| REQ-CORE-02 | Program-enforced contract validation (task count 1–50, cycle detection, parallel cap, file bounds, research citation, repro scripts, budgets) | `check.py` | Expanded to 11 rules including **parallel disjoint file checks**, UFB/council checks, and polyglot repro suffixes (`.py/.sh/.ps1/.mjs/.js`) |
| REQ-CORE-03 | Red-green loop: branch from `last_green`, rollback on red via `git reset --hard`, 200-line log tail feedback, max 2 attempts before research gate | `redgreen.py` | Adds `split_repro_task()` to isolate persistent regressions into `repro:<case-id>` micro-tasks automatically |
| REQ-CORE-04 | Size-tiered pre-work & post-mortem research budgets (`trivial`/`small`/`medium`/`large`) + cross-task `KnowledgeBase` (`worked`/`pitfall`) | `research.py` | Bilingual `strategy_cites()` supporting both space-separated English terms and CJK keyword phrases |
| REQ-CORE-05 | Deterministic task state machine (`draft -> ready -> assigned -> in_progress -> evidence_wait -> gating -> merged -> done`, plus `stuck`/`escalated`/`paused`) | `state.py` | Preserved verbatim with full legality & event transition checks |
| REQ-CORE-06 | Tamper-evident append-only SHA-256 hash-chained `EventLog` (`events.jsonl` + `.fired` sidecar) | `events.py` | Extended with info-flow, council, UFB, gate, and hook event kinds |
| REQ-CORE-07 | SQLite query projection (`tasks`, `regression_events`, `decisions`, `events`, `metrics`) + `fire_pending` | `projection.py` | Extended with `intake_items`, `council_runs`, and `ufb_items` tables |
| REQ-CORE-08 | Supervision: 30-min stall detection, 2-stuck escalation, 5-element escalation report, metric-rebound `auto_resume` | `supervise.py` | Preserved with structured cost & repro-command resolution |
| REQ-CORE-09 | Configurable multi-step quality `GatePipeline` (`gate.yml`) | `gate.py` | Polyglot steps (`npm`, `pytest`, `node`, `cargo`, etc.) + persistent `gate_receipt.json` bound to `tree_fingerprint` |
| REQ-CORE-10 | Pre-gate `Reviewer` (blocks test deletion, >500 added lines, flags `TODO`/`FIXME`, optional LLM engine review) | `reviewer.py` | Polyglot test path matching (`.py`, `.spec.mjs/ts/js`, `.test.*`, `_test.go`, `_test.rs`) |
| REQ-CORE-11 | Remote CI watch (`GithubCIWatch` / `GitlabCIWatch`) feeding back through the same red-green event path | `ciadapter.py` | Preserved with offline mockable polling |
| REQ-CORE-12 | Cross-platform process resource guard (`enforce` / `overload` / `terminate`) | `guard.py` | Windows `tasklist`/`taskkill` + POSIX `ps`/`SIGKILL` |
| REQ-CORE-13 | Requirement clarifier (`needs_clarification`, one question at a time, options, markdown log) | `clarify.py` | Bilingual Chinese + English vague-word detection |
| REQ-CORE-14 | `spec-kit` importer (`plan.md`/`tasks.md` -> `plan.yml`) | `importspec.py` | Preserved with configurable repo path & task cap |
| REQ-CORE-15 | Zero-dependency HTTP Decision Board with token auth & XSS escaping | `web.py` | Added `SO_REUSEADDR`, plus live Intake/UFB & Review Council views and JSON APIs |

---

## 2. New Requirements Added (Missing from Original `superdev`)

| ID | Missing Requirement | Root Pain It Solves | Implementation |
|---|---|---|---|
| REQ-NEW-01 | **User Information Flow Pipeline** (`capture -> clarify -> classify -> embed -> verify`) | User instructions or review requirements given in chat get forgotten in future iterations | `intake.py` (`IN-001..N` ledger + routing into tasks, council roles, rules, UFBs, specs) |
| REQ-NEW-02 | **Permanent Review Council with Veto & Freshness** | Ad-hoc `define_subagent` review roles vanish on new sessions or pass with stale screenshots after late edits | `council.py` + `fingerprint.py` (verdicts bound to `tree_fingerprint`; `veto: true` blocks; stale PASS invalidated) |
| REQ-NEW-03 | **UFB Zero-Regression Ledger** | User-reported real-device bugs are fixed once then regress later | `ufb.py` (monotonic `UFB-01..N`; cannot verify/close without an existing non-backdoor test file & fresh green gate) |
| REQ-NEW-04 | **Permanent Project Rules SSOT (`rules.yml` <-> `AGENTS.md`)** | Ad-hoc rules drift or get overwritten across iterations | `rules.py` (fenced `<!-- superdev-agy:rules:start/end -->` sync preserving surrounding user notes) |
| REQ-NEW-05 | **Zero-Backdoor & Real-Evidence Gate** | Tests pass by passing `?debug=1` or mocking real E2E flows while real users hit broken onboarding | `evidence.py` (static backdoor pattern scanner + strict separation of `mock_only` vs real artifact receipts) |
| REQ-NEW-06 | **Explore vs Strict Operating Modes** | Heavy task-ledger gating slows 0->1 UI/art/gameplay exploration; lack of strict mode ruins late-stage stabilization | `ledger.py` `mode: explore | strict` + `agy_hooks.py` mode-aware `Stop` gating |
| REQ-NEW-07 | **Real Engine Adapters (CLI + AGY SDK + Native Workflows)** | Original `superdev` only had `EchoEngine` and no Antigravity worker/workflow wiring | `engines.py` (`SubprocessCliEngine`, `AntigravitySdkEngine`) + `workflows/` (`run_workflow` parallel scripts) |
| REQ-NEW-08 | **Antigravity Native Plugin & Bounded Synchronous Hooks** | Putting polling daemons or long waits inside `Stop` freezes the UI and hits `MAX_FORCED_INVOCATIONS` | `plugin/` (`plugin.json`, root `hooks.json`, `rules/AGENTS.md`, `skills/`) + `agy_hooks.py` (fast checks, `terminationReason` guard, `max_stop_retries` anti-loop) |
| REQ-NEW-09 | **Feishu Beta Delivery & Approval Gate** | Agents either skip human beta validation per iteration or spam Feishu with long debug dumps | `feishu.py` + `beta.py` (<=5 lines / <=150 chars message redlines, anti-spam lock while `awaiting_feedback`, conservative approval classifier, next-phase lock) |
| REQ-NEW-10 | **Zero-Bother Process Self-Evolution (`ProcessReflection`)** | Feedback is fixed only as a code patch without removing the human reading/action/reply/thinking burden permanently | `beta.py` + `superdev_beta_reflection_workflow.py` (Track A graded upgrade `test_or_gate > rule_or_checklist > workflow_or_node > new_role` with verified `upgrade_ref` + Track B UFB regression) |
| REQ-NEW-11 | **Global / Project / Session Trigger Switch** | Global Antigravity installation needs clean per-repo opt-out, global opt-out with per-repo opt-in, and one-shot env bypass | `switch.py` + `agy_hooks.py` + `cli.py` (`env > .superdev/{disabled,enabled} > ~/.gemini/config/superdev-antigravity.json`) |
| REQ-NEW-12 | **First-Principles Auto-Checks & 3-Part Beta Brief** | Iteration retrospectives drift into unverified slogans and omit what principles evolved or what AI caught proactively | `principles.py` + `beta.py` (`FP-XX` bound to verified `check_ref`, `record_ai_caught` with honest-zero safeguard, `.superdev/beta_briefs/<round>.md`, Feishu digest `<=150` chars) |
