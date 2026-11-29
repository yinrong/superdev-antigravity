"""Deterministic repository source-tree fingerprinting.

Used by GatePipeline, CouncilRegistry, UfbLedger, and the Stop hook so that
gate receipts and review council verdicts automatically become stale whenever
any tracked or untracked source/config/test file changes on disk. Runtime
artifacts under .superdev/.runtime/, council_runs/, gate_receipt.json,
projection.db, status.yml, and events.jsonl are excluded so recording evidence
never invalidates the tree fingerprint it certifies.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

IGNORED_DIRS = frozenset({
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "dist",
    "build",
    ".tmp",
    ".venv",
    "venv",
})

# Bookkeeping/runtime files under .superdev/ that record verdicts, receipts, and task states
# rather than source code or gate/council/rule definitions
IGNORED_SUPERDEV_PREFIXES = (
    ".superdev/.runtime/",
    ".superdev/council_runs/",
    ".superdev/beta_briefs/",
    ".superdev/projection.db",
    ".superdev/events.jsonl",
    ".superdev/gate_receipt.json",
    ".superdev/status.yml",
    ".superdev/plan.yml",
    ".superdev/intake.yml",
    ".superdev/ufb.yml",
    ".superdev/beta.yml",
    ".superdev/kb.yml",
    ".superdev/disabled",
    ".superdev/enabled",
)

IGNORED_SUFFIXES = (".pyc", ".pyo", ".tmp")


def _is_ignored(rel_posix: str) -> bool:
    parts = rel_posix.split("/")
    if any(p in IGNORED_DIRS or p.endswith(".egg-info") for p in parts[:-1]):
        return True
    if any(rel_posix.startswith(prefix) for prefix in IGNORED_SUPERDEV_PREFIXES):
        return True
    if rel_posix.endswith(IGNORED_SUFFIXES):
        return True
    return False


def compute_tree_fingerprint(repo_root: str | Path) -> str:
    """Compute a deterministic SHA-256 fingerprint of all non-ignored files under repo_root."""
    root = Path(repo_root).resolve()
    if not root.exists():
        return hashlib.sha256(b"missing-root").hexdigest()

    entries: list[str] = []
    for dirpath, dirnames, filenames in os.walk(root):
        # Prune ignored directories in place to keep traversal fast on large repos
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in IGNORED_DIRS and not d.endswith(".egg-info")
        )
        rel_dir = Path(dirpath).resolve().relative_to(root).as_posix()
        if rel_dir != "." and (
            rel_dir == ".superdev/.runtime"
            or rel_dir.startswith(".superdev/.runtime/")
            or rel_dir == ".superdev/council_runs"
            or rel_dir.startswith(".superdev/council_runs/")
            or rel_dir == ".superdev/beta_briefs"
            or rel_dir.startswith(".superdev/beta_briefs/")
        ):
            dirnames[:] = []
            continue

        for name in sorted(filenames):
            full = Path(dirpath) / name
            rel = full.relative_to(root).as_posix()
            if _is_ignored(rel):
                continue
            h = hashlib.sha256()
            try:
                with open(full, "rb") as f:
                    while chunk := f.read(65536):
                        h.update(chunk)
            except OSError:
                continue
            entries.append(f"{rel}:{h.hexdigest()}")

    entries.sort()
    digest = hashlib.sha256("\n".join(entries).encode("utf-8")).hexdigest()
    return digest
