"""Quality-gate pipeline: polyglot multi-step gating + fingerprint-bound receipts."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from superdev_agy import events as ev
from superdev_agy.engines import RegressionResult
from superdev_agy.evidence import GateReceipt, save_gate_receipt
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.redgreen import tail_lines

__all__ = [
    "DEFAULT_TEST_COMMAND",
    "DEFAULT_STEP_TIMEOUT",
    "GATE_CONFIG_FILENAME",
    "GateStep",
    "GatePipeline",
]

DEFAULT_TEST_COMMAND = [sys.executable, "-m", "pytest", "-q"]
DEFAULT_STEP_TIMEOUT = 120
GATE_CONFIG_FILENAME = "gate.yml"


@dataclass(frozen=True)
class GateStep:
    name: str
    command: list[str]
    timeout: int = DEFAULT_STEP_TIMEOUT
    mock_only: bool = False


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _resolve_command(cmd: list[str]) -> list[str]:
    if not cmd:
        return cmd
    resolved = list(cmd)
    if resolved[0] in ("python", "python3"):
        resolved[0] = sys.executable
    elif not os.path.isabs(resolved[0]):
        found = shutil.which(resolved[0])
        if found:
            resolved[0] = found
    return resolved


class GatePipeline:
    """Executes configurable lint/type/test/build/e2e steps as a RegressionRunner."""

    def __init__(self, steps: list[GateStep]):
        self.steps = list(steps)

    def run(self, module_dir: str) -> RegressionResult:
        for step in self.steps:
            ok, output = self._execute(step, module_dir)
            if not ok:
                return RegressionResult(green=False, log_tail=tail_lines(output))
        return RegressionResult(green=True, commit_sha="gate")

    def run_and_record(
        self,
        repo_root: str | Path,
        *,
        evidence_paths: list[str] | None = None,
        event_log: ev.EventLog | None = None,
    ) -> tuple[RegressionResult, GateReceipt]:
        root = Path(repo_root).resolve()
        res = self.run(str(root))
        fp = compute_tree_fingerprint(root)
        mock_only = bool(self.steps) and all(s.mock_only for s in self.steps)
        receipt = GateReceipt(
            green=res.green,
            tree_fingerprint=fp,
            steps_run=[s.name for s in self.steps],
            mock_only=mock_only,
            evidence_paths=list(evidence_paths or []),
        )
        sd_dir = root / ".superdev"
        if sd_dir.is_dir():
            save_gate_receipt(sd_dir, receipt)
        if event_log is not None:
            event_log.append(
                ev.GATE_PASSED if res.green else ev.GATE_FAILED,
                {"fingerprint": fp, "steps": receipt.steps_run, "mock_only": mock_only},
            )
        return res, receipt

    def _execute(self, step: GateStep, module_dir: str) -> tuple[bool, str]:
        header = f"[gate:{step.name}] "
        cmd = _resolve_command(step.command)
        try:
            proc = subprocess.run(
                cmd,
                cwd=module_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=step.timeout,
            )
        except subprocess.TimeoutExpired as e:
            partial = "\n".join(p for p in (_text(e.stdout), _text(e.stderr)) if p)
            msg = header + f"timed out ({step.timeout}s): {' '.join(step.command)}"
            return False, f"{msg}\n{partial}" if partial else msg
        except OSError as e:
            return False, header + f"cannot execute: {' '.join(step.command)}: {e}"
        if proc.returncode != 0:
            combined = "\n".join(p for p in ((proc.stdout or ""), (proc.stderr or "")) if p)
            msg = header + f"exit {proc.returncode}"
            return False, f"{msg}\n{combined}" if combined else msg
        return True, ""

    @classmethod
    def config_exists(cls, project_dir: str | Path) -> bool:
        p = Path(project_dir)
        return (p / ".superdev" / GATE_CONFIG_FILENAME).is_file() or (p / GATE_CONFIG_FILENAME).is_file()

    @classmethod
    def from_config(cls, module_dir: str | Path) -> "GatePipeline":
        base = Path(module_dir)
        sd_cfg = base / ".superdev" / GATE_CONFIG_FILENAME
        root_cfg = base / GATE_CONFIG_FILENAME
        path = sd_cfg if sd_cfg.is_file() else root_cfg
        if not path.is_file():
            return cls([GateStep(name="test", command=list(DEFAULT_TEST_COMMAND))])
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        return cls(cls._parse_steps(data, path))

    @staticmethod
    def _parse_steps(data: object, path: Path) -> list[GateStep]:
        if not isinstance(data, dict):
            raise ValueError(f"{GATE_CONFIG_FILENAME} top level must be a mapping: {path}")
        raw_steps = data.get("steps")
        if not isinstance(raw_steps, list) or not raw_steps:
            raise ValueError(f"{GATE_CONFIG_FILENAME} needs a non-empty steps list: {path}")
        steps: list[GateStep] = []
        for i, item in enumerate(raw_steps, 1):
            if not isinstance(item, dict) or "name" not in item or "command" not in item:
                raise ValueError(f"{GATE_CONFIG_FILENAME} step {i} is missing name or command: {path}")
            command = item["command"]
            if isinstance(command, str):
                command = shlex.split(command, posix=os.name != "nt")
            if not isinstance(command, list) or not all(isinstance(c, str) for c in command):
                raise ValueError(
                    f"{GATE_CONFIG_FILENAME} step {i} command must be a list of strings: {path}"
                )
            steps.append(
                GateStep(
                    name=str(item["name"]),
                    command=list(command),
                    timeout=int(item.get("timeout", DEFAULT_STEP_TIMEOUT)),
                    mock_only=bool(item.get("mock_only", False)),
                )
            )
        return steps
