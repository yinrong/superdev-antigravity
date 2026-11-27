import sys

import pytest

from superdev_agy.engines import (
    AntigravitySdkEngine,
    EchoEngine,
    EngineUnavailableError,
    GitOps,
    SubprocessCliEngine,
)


def test_echo_and_subprocess_cli_engine(tmp_path):
    e = EchoEngine(["one"])
    assert e.run_round("t", "c") == "one"
    with pytest.raises(RuntimeError):
        e.run_round("t", "c")

    # Real subprocess CLI engine using python -c
    cli = SubprocessCliEngine(
        [sys.executable, "-c", "import sys; print('ECHO:' + sys.stdin.read().splitlines()[0])"],
        cwd=str(tmp_path),
    )
    out = cli.run_round("fix bug", "ctx")
    assert out == "ECHO:Task: fix bug"

    missing = SubprocessCliEngine(["definitely-missing-binary-xyz-12345"])
    with pytest.raises(EngineUnavailableError):
        missing.run_round("a", "b")


def test_antigravity_sdk_engine_unavailable_or_callable():
    sdk = AntigravitySdkEngine()
    try:
        import google.antigravity  # type: ignore # noqa: F401
    except ImportError:
        with pytest.raises(EngineUnavailableError):
            sdk.run_round("task", "ctx")


def test_git_ops_dry_run():
    g = GitOps(dry_run=True)
    assert g.rev_parse("HEAD") == "HEAD"
    g.checkout_b("superdev/T1", "HEAD")
    g.reset_hard("HEAD")
    assert len(g.commands) == 3
