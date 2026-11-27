# Contributing to superdev-antigravity

1. **Register changes in the ledger first**: capture new requests via `superdev-agy intake add` and classify them into `.superdev/plan.yml`, `.superdev/council.yml`, `.superdev/rules.yml`, or `.superdev/ufb.yml`.
2. **Never delete tests or introduce backdoors**: keep all tests green and non-backdoor across Python 3.11+ on both Windows and Linux.
3. **Run full checks before submitting**:
   ```bash
   python -m pytest -v
   python examples/see_antigravity_lifecycle.py
   python superdev_agy_cli.py check .superdev/plan.yml
   python superdev_agy_cli.py gate run
   ```
