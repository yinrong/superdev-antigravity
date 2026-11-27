from superdev_agy.projection import Projection
from superdev_agy.research import (
    KnowledgeBase,
    budget,
    can_research,
    derive_from_events,
    strategy_cites,
    sync_from_projection,
)


def test_budgets_and_bilingual_strategy_cites(tmp_path):
    assert budget("trivial").max_calls == 0
    assert budget("small").max_calls == 2
    assert budget("medium").max_calls == 10
    assert budget("large").needs_approval is True
    assert can_research(1, "small") is True
    assert can_research(2, "small") is False

    assert strategy_cites("Apply lock-contention fix", "- lock-contention: concurrent writes collide")
    assert strategy_cites("先做幂等键去重处理", "- 幂等键：提交前先去重")
    assert not strategy_cites("Try random patch", "- idempotency-key: dedupe first")


def test_kb_and_distillation_from_projection(tmp_path):
    kb = KnowledgeBase(tmp_path / "kb.yml")
    assert kb.record("pitfall", "sqlite-lock", "close connections before tempdir cleanup") is True
    assert kb.record("pitfall", "sqlite-lock", "close connections before tempdir cleanup") is False
    assert "sqlite-lock" in kb.inject("medium")
    assert kb.inject("trivial") == ""

    with Projection(tmp_path / "projection.db") as proj:
        proj.conn.execute(
            "INSERT INTO tasks (task_id, project, status) VALUES ('T1', 'p', 'in_progress')"
        )
        proj.record_regression("T1", 1, False, "c1", "E AssertionError: timeout")
        proj.record_regression("T1", 2, False, "c2", "E AssertionError: timeout")
        proj.record_regression("T1", 3, True, "c3", "")
        added = sync_from_projection(kb, proj, "p")
        assert added == 1
        assert sync_from_projection(kb, proj, "p") == 0

    derived = derive_from_events([
        {"task_id": "T2", "attempt": 1, "green": 0, "log_tail": "E ValueError: bad config"}
    ])
    assert derived[0][0] == "pitfall"
