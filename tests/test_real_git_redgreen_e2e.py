import subprocess
import sys
from pathlib import Path

from superdev_agy.engines import GitOps
from superdev_agy.events import EventLog
from superdev_agy.gate import GatePipeline, GateStep
from superdev_agy.redgreen import REASON_CITED, RedGreenLoop, TaskSpec
from superdev_agy.research import KnowledgeBase


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def test_real_git_redgreen_rollback_and_green_recovery(tmp_path):
    repo = tmp_path / "real_repo"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "ci-bot")
    _git(repo, "config", "user.email", "ci-bot@example.com")

    (repo / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (repo / "test_calc.py").write_text("from calc import add\ndef test_add():\n    assert add(2, 3) == 5\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "initial green")
    green_sha = _git(repo, "rev-parse", "HEAD")

    class _FileEditingEngine:
        def __init__(self, payloads):
            self._payloads = list(payloads)

        def run_round(self, task_desc, context):
            code = self._payloads.pop(0)
            (repo / "calc.py").write_text(code, encoding="utf-8")
            return "edited calc.py"

    runner = GatePipeline([GateStep(name="pytest", command=[sys.executable, "-m", "pytest", "-q"], timeout=30)])
    git_ops = GitOps(cwd=str(repo), dry_run=False)
    log = EventLog(repo / "events.jsonl")
    kb = KnowledgeBase(repo / "kb.yml")
    kb.record("pitfall", "wrong-op", "do not subtract inside add()")

    # Round 1: 2 consecutive broken edits -> real git reset --hard restores clean green calc.py
    engine1 = _FileEditingEngine([
        "def add(a, b):\n    return a - b\n",
        "def add(a, b):\n    return 0\n",
    ])
    spec = TaskSpec(
        id="T-real",
        module=str(repo),
        base=green_sha,
        title="support add",
        size="medium",
        research_notes="addition: use a + b directly",
        strategy="fix wrong-op by returning a + b",
        strategy_changes=1,
    )
    loop1 = RedGreenLoop(engine1, runner, git_ops, log, knowledge_base=kb)
    r1 = loop1.round(spec)
    assert r1.reason == REASON_CITED
    # Verify real git reset --hard rolled calc.py back to the clean green baseline!
    assert "return a + b" in (repo / "calc.py").read_text(encoding="utf-8")

    # Round 2: cited fix passes real pytest GatePipeline
    engine2 = _FileEditingEngine(["def add(a, b):\n    return a + b\n"])
    r2 = RedGreenLoop(engine2, runner, git_ops, log, knowledge_base=kb).round(spec)
    assert r2.green is True
    assert log.verify() == (True, 0)
