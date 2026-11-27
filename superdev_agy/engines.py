"""Engines, regression runner protocol, real CLI/AGY-SDK adapters, and GitOps wrapper."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "GitError",
    "EngineError",
    "EngineUnavailableError",
    "Engine",
    "RegressionResult",
    "RegressionRunner",
    "EchoEngine",
    "SubprocessCliEngine",
    "AntigravitySdkEngine",
    "GitOps",
]


class GitError(Exception):
    """A git command failed: non-zero exit, timeout, or missing executable."""


class EngineError(Exception):
    """An execution engine failed during run_round."""


class EngineUnavailableError(EngineError):
    """Optional external CLI or SDK engine is not installed on this machine."""


class Engine(Protocol):
    def run_round(self, task_desc: str, context: str) -> str:
        ...


@dataclass(frozen=True)
class RegressionResult:
    green: bool
    commit_sha: str = ""
    log_tail: str = ""


class RegressionRunner(Protocol):
    def run(self, module: str) -> RegressionResult:
        ...


class EchoEngine:
    """Deterministic scripted engine for offline tests and demos."""

    def __init__(self, outputs: Sequence[str]):
        self._pending = list(outputs)
        self.calls: list[tuple[str, str]] = []

    @property
    def pending(self) -> list[str]:
        return list(self._pending)

    def run_round(self, task_desc: str, context: str) -> str:
        self.calls.append((task_desc, context))
        if not self._pending:
            raise RuntimeError(
                "EchoEngine script exhausted: run_round was called more times than provided"
            )
        return self._pending.pop(0)


class SubprocessCliEngine:
    """Real worker adapter executing an external CLI agent command (e.g., agy/codex/claude).

    Formats `command` tokens substituting `{prompt}` if present; otherwise passes the
    prompt on stdin. Fails gracefully with EngineUnavailableError if executable is missing.
    """

    def __init__(
        self,
        command: Sequence[str],
        cwd: str | None = None,
        timeout: int = 300,
    ):
        self.command = list(command)
        self.cwd = cwd
        self.timeout = timeout

    def run_round(self, task_desc: str, context: str) -> str:
        if not self.command:
            raise EngineUnavailableError("Empty CLI engine command")
        exe = self.command[0]
        if shutil.which(exe) is None:
            raise EngineUnavailableError(f"CLI engine executable not found on PATH: {exe}")
        prompt = f"Task: {task_desc}\n\nContext:\n{context}".strip()
        uses_placeholder = any("{prompt}" in tok for tok in self.command)
        cmd = [tok.replace("{prompt}", prompt) for tok in self.command]
        stdin_text = None if uses_placeholder else prompt
        try:
            proc = subprocess.run(
                cmd,
                cwd=self.cwd,
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout,
            )
        except subprocess.TimeoutExpired as e:
            raise EngineError(f"CLI engine timed out ({self.timeout}s): {exe}") from e
        except OSError as e:
            raise EngineError(f"CLI engine execution failed: {e}") from e
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise EngineError(f"CLI engine exited with {proc.returncode}: {err[-500:]}")
        return (proc.stdout or "").strip()


class AntigravitySdkEngine:
    """Adapter for the public google-antigravity Python SDK (optional runtime dependency)."""

    def __init__(self, system_instructions: str = "You are a disciplined superdev worker."):
        self.system_instructions = system_instructions

    def run_round(self, task_desc: str, context: str) -> str:
        try:
            from google.antigravity import Agent, CapabilitiesConfig, LocalAgentConfig  # type: ignore
        except ImportError as e:
            raise EngineUnavailableError(
                "google-antigravity Python SDK is not installed (`pip install google-antigravity`); "
                "use native Antigravity run_workflow / swarm inside the IDE or App, or SubprocessCliEngine."
            ) from e

        async def _invoke() -> str:
            cfg = LocalAgentConfig(
                system_instructions=self.system_instructions,
                capabilities=CapabilitiesConfig(),
            )
            async with Agent(cfg) as agent:
                resp = await agent.chat(f"Task: {task_desc}\n\nContext:\n{context}".strip())
                chunks: list[str] = []
                async for tok in resp:
                    chunks.append(str(tok))
                return "".join(chunks).strip()

        return asyncio.run(_invoke())


class GitOps:
    """Wraps git operations for red-green branching, hard rollback, diffing, and status."""

    timeout_seconds = 30

    def __init__(self, cwd: str | None = None, dry_run: bool = False):
        self.cwd = cwd
        self.dry_run = dry_run
        self.commands: list[list[str]] = []

    def _git(self, *args: str) -> str:
        cmd = ["git", *args]
        self.commands.append(list(cmd))
        if self.dry_run:
            return ""
        try:
            proc = subprocess.run(
                cmd,
                cwd=self.cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.timeout_seconds,
            )
        except subprocess.TimeoutExpired as e:
            raise GitError(f"git timed out ({self.timeout_seconds}s): {' '.join(cmd)}") from e
        except OSError as e:
            raise GitError(f"git cannot be executed: {' '.join(cmd)}: {e}") from e
        if proc.returncode != 0:
            stderr = (proc.stderr or "").strip()
            raise GitError(f"git failed (exit {proc.returncode}): {' '.join(cmd)}: {stderr}")
        return (proc.stdout or "").strip()

    def rev_parse(self, ref: str) -> str:
        out = self._git("rev-parse", ref)
        return ref if self.dry_run else out

    def checkout_b(self, branch: str, base: str) -> str:
        return self._git("checkout", "-B", branch, base)

    def reset_hard(self, ref: str) -> str:
        return self._git("reset", "--hard", ref)

    def clean_fd(self) -> str:
        return self._git("clean", "-fd")

    def diff(self, base_ref: str = "HEAD") -> str:
        return self._git("diff", base_ref)

    def status_porcelain(self) -> str:
        return self._git("status", "--porcelain")
