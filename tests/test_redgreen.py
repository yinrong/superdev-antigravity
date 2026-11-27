from superdev_agy.engines import EchoEngine, GitOps, RegressionResult
from superdev_agy.events import EventLog
from superdev_agy.ledger import Plan, Task, load_plan, save_plan
from superdev_agy.redgreen import REASON_CITED, RedGreenLoop, TaskSpec, split_repro_task


class _ScriptedRunner:
    def __init__(self, greens):
        self._greens = list(greens)

    def run(self, module):
        g = self._greens.pop(0)
        return RegressionResult(green=g, commit_sha="sha-1", log_tail="E AssertionError: timeout")


def test_redgreen_two_reds_research_citation_and_repro_split(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    git = GitOps(dry_run=True)

    # Without research citation -> stuck
    spec_stuck = TaskSpec(id="T1", module="m", base="abc", research_notes="timeout: wait", strategy="", strategy_changes=0)
    res_stuck = RedGreenLoop(EchoEngine(["a", "b"]), _ScriptedRunner([False, False]), git, log).round(spec_stuck)
    assert res_stuck.stuck is True

    # With research citation -> REASON_CITED, then round 2 green
    spec_ok = TaskSpec(
        id="T1",
        module="m",
        base="abc",
        research_notes="timeout: increase pool timeout",
        strategy="increase pool timeout setting",
        strategy_changes=1,
    )
    loop = RedGreenLoop(EchoEngine(["a", "b", "c"]), _ScriptedRunner([False, False, True]), git, log)
    r1 = loop.round(spec_ok)
    assert r1.stuck is False and r1.reason == REASON_CITED
    r2 = loop.round(spec_ok)
    assert r2.green is True

    plan_path = tmp_path / "plan.yml"
    save_plan(Plan(project="p", tasks=[Task(id="T1", title="x", status="stuck", size="medium")]), plan_path)
    repro = split_repro_task(plan_path, "T1", "timeout-case", "tests/repro_timeout.py", event_log=log)
    assert repro.id == "repro:timeout-case"
    reloaded = load_plan(plan_path)
    assert "repro:timeout-case" in reloaded.tasks[0].depends_on
