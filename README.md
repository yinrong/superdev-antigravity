# superdev-antigravity

**Antigravity-native execution-reliability and information-flow control tower.**

[![CI](https://github.com/yinrong/superdev-antigravity/actions/workflows/tests.yml/badge.svg)](https://github.com/yinrong/superdev-antigravity/actions/workflows/tests.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)

**English** · [简体中文](README.zh-CN.md) · [Requirements](docs/REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md)

`superdev-antigravity` merges [superdev](https://github.com/yinrong/superdev)'s deterministic software-delivery discipline with **Google Antigravity's native customization & orchestration primitives** (`plugin.json`, `hooks.json`, `rules/AGENTS.md`, `skills/`, `run_workflow`, and `swarm`), while adding the missing **information-flow and permanent-governance** layer needed for long-lived products:

- **Information Flow Pipeline (`intake`)**: capture raw user instructions -> clarify vague terms (`clarify`) -> classify & embed into tasks, permanent Review Council roles, `AGENTS.md` rules, or UFB regressions so nothing asked in chat gets forgotten next iteration.
- **Permanent Review Council (`council`)**: Git-versioned `.superdev/council.yml` executed in parallel via Antigravity `run_workflow`, with `veto` support and `tree_fingerprint` freshness checks (editing a file automatically invalidates stale PASS verdicts).
- **UFB Zero-Regression Ledger (`ufb`)**: monotonic `UFB-01..N` user-feedback bugs that cannot verify/close without an existing, backdoor-free regression test and a fresh green gate.
- **Zero-Backdoor & Evidence Gate (`evidence` + `gate`)**: polyglot `.superdev/gate.yml`, test-deletion blocking, and static backdoor scanning.
- **Feishu Beta Loop & First-Principles Self-Evolution (`feishu` + `beta` + `principles`)**: sends concise (`<=5 lines`, `<=150 chars`) beta notices to Feishu, blocks next-phase progression until human approval, distills human feedback into versioned first-principles auto-checks (`.superdev/principles.yml` + `AGENTS.md`), tracks proactively caught AI fixes (with honest `0` allowed when clean), and writes a 3-part delivery brief (`.superdev/beta_briefs/<round>.md`).
- **Explore vs Strict Mode (`mode`)**: iterate fast during 0->1 prototyping (`explore`), then flip to `strict` so bounded Antigravity `Stop` hooks enforce every invariant without infinite loops.

---

## 15-Second Offline Demo (No API Key Required)

```bash
python examples/see_antigravity_lifecycle.py
```

Demonstrates the full lifecycle in an isolated temp repo:
`Intake Capture -> Clarify -> Classify (Council Role + UFB + Task) -> Red-Green Rollback -> 2-Red KB Research -> Gate PASS -> Stale Council Blocks Stop Hook -> Fresh Council PASS Allows Stop Hook -> EventLog Hash-Chain Verify`.

---

## 60-Second Quickstart

```bash
git clone https://github.com/yinrong/superdev-antigravity
cd superdev-antigravity
pip install -e ".[dev]"
python -m pytest -v
```

Initialize any target workspace and install the native Antigravity plugin into `.agents/plugins/superdev-antigravity/`:

```bash
superdev-agy init /path/to/your/repo --mode explore
# Later when hardening for release:
superdev-agy mode strict --project /path/to/your/repo
```

Or deploy globally for Antigravity (`~/.gemini/config/plugins/superdev-antigravity/`):

```bash
superdev-agy install-plugin --global
superdev-agy switch on --global   # enable globally (default)
```

Toggle activation per project, globally, or per command (`env > project sentinel > global config`):

```bash
superdev-agy switch off --project /path/to/repo   # disable for one repo
superdev-agy switch on --project /path/to/repo    # force-enable even if global is off
superdev-agy switch auto --project /path/to/repo  # follow global default
superdev-agy switch status --project /path/to/repo
SUPERDEV_DISABLED=1 python ...                    # one-shot bypass via env
```

---

## Architecture Highlights

- **Hooks stay fast & bounded (`superdev_agy/agy_hooks.py`)**: `SessionStart`, `PreToolUse`, `PostToolUse`, `PreInvocation`, and `Stop` execute in milliseconds/seconds. `Stop` checks `terminationReason == "NO_TOOL_CALL"` and enforces `max_stop_retries` so Antigravity never hits infinite continuation loops.
- **Heavy parallel work runs inside Antigravity (`workflows/`)**: `superdev_council_workflow.py` and `superdev_dispatch_workflow.py` use `run_workflow`'s `parallel()` and `agent(..., schema=..., workspace="share")` directly.
- **Project-agnostic & polyglot**: configurable `owned_prefixes`, multi-language test-path guards (`.py`, `.spec.mjs/ts/js`, `.test.*`, `_test.go`, `_test.rs`), and `.superdev/gate.yml` pipelines.
- **All 17 `superdev` core capabilities preserved**: Git-versioned ledger, 11-rule contract check, red-green rollback, research budgets, `KnowledgeBase`, state machine, SHA-256 hash-chained `EventLog`, SQLite projection, 5-part supervision reports, cross-platform resource guard, CI watches, `spec-kit` import, and localhost `DecisionWeb` board (`superdev-agy web`).

---

## License

[Apache-2.0](LICENSE) © 2026 superdev-antigravity contributors
