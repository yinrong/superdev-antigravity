"""Polyglot pre-gate Reviewer worker: blocks test deletions, oversized diffs, and flags TODO/FIXME."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from superdev_agy.engines import Engine

__all__ = ["ReviewResult", "Reviewer"]


@dataclass(frozen=True)
class ReviewResult:
    verdict: str
    comments: list[str] = field(default_factory=list)


_TEST_PATH_RE = re.compile(
    r"(?:^|[\\/])tests?[\\/]"
    r"|(?:^|[\\/])__tests__[\\/]"
    r"|(?:^|[\\/])test_[^\\/]+\.py$"
    r"|(?:^|[\\/])[^\\/]+_test\.py$"
    r"|(?:^|[\\/])[^\\/]+\.(?:spec|test)\.(?:[cm]?[jt]sx?)$"
    r"|(?:^|[\\/])[^\\/]+_test\.go$"
    r"|(?:^|[\\/])[^\\/]+_test\.rs$"
)
_TODO_RE = re.compile(r"TODO|FIXME")


def _strip_ab_prefix(path: str) -> str:
    return path[2:] if path[:2] in ("a/", "b/") else path


def _is_test_path(path: str) -> bool:
    return bool(_TEST_PATH_RE.search(path.strip().strip('"')))


class Reviewer:
    """Polyglot diff reviewer before gating."""

    PASS = "pass"
    NEEDS_FIX = "needs_fix"
    MAX_ADDED_LINES = 500

    def __init__(self, engine: Engine | None = None, max_added_lines: int = MAX_ADDED_LINES):
        self.engine = engine
        self.max_added_lines = max_added_lines

    def review(self, diff_text: str) -> ReviewResult:
        lines = (diff_text or "").splitlines()
        comments: list[str] = []
        blocking = False

        analysis = self._engine_analysis(diff_text or "")
        if analysis:
            comments.append(f"engine analysis: {analysis}")

        deleted_tests = self._deleted_test_files(lines)
        if deleted_tests:
            blocking = True
            for path in deleted_tests:
                comments.append(
                    f"deleted test file: {path}; tests may only grow, restore it or state the reason"
                )

        added = [ln for ln in lines if ln.startswith("+") and not ln.startswith("+++")]
        if len(added) > self.max_added_lines:
            blocking = True
            comments.append(
                f"added {len(added)} lines, over the {self.max_added_lines}-line limit, split it up before submitting"
            )

        todo_hits = [ln for ln in added if _TODO_RE.search(ln)]
        if todo_hits:
            comments.append(
                f"added code contains TODO/FIXME ({len(todo_hits)} spots), clean them up or register them as tasks"
            )

        verdict = self.NEEDS_FIX if blocking else self.PASS
        return ReviewResult(verdict=verdict, comments=comments)

    def gate(self, review: ReviewResult) -> bool:
        return review.verdict == self.PASS

    def _engine_analysis(self, diff_text: str) -> str:
        if self.engine is None:
            return ""
        try:
            out = self.engine.run_round(
                "Review the following diff: check test coverage, naming, obvious defects",
                diff_text,
            )
        except Exception:
            return ""
        return (out or "").strip()

    @staticmethod
    def _deleted_test_files(lines: list[str]) -> list[str]:
        deleted: list[str] = []
        source = ""
        for line in lines:
            if line.startswith("--- "):
                source = _strip_ab_prefix(line[4:].strip())
            elif line.startswith("+++ "):
                target = line[4:].strip()
                if target == "/dev/null" and source and _is_test_path(source):
                    deleted.append(source)
        return deleted
