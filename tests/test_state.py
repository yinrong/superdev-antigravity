from superdev_agy import events as ev
from superdev_agy import state


def test_legal_transitions_and_illegal_messages():
    assert state.can_transition("draft", "ready")
    assert not state.can_transition("draft", "merged")
    assert state.illegal("draft", "merged") is not None
    assert state.illegal("paused", "in_progress") is None
    assert state.illegal("bogus", "ready") is not None


def test_handle_event_rules():
    nxt, action = state.handle_event(ev.TASK_CREATED, "draft")
    assert nxt == "ready"
    assert "projection" in action

    nxt, err = state.handle_event(ev.EXPERT_DECIDED, "stuck")
    assert nxt is None
    assert "escalated" in err

    nxt, _ = state.handle_event(ev.METRICS_STALL, "in_progress")
    assert nxt == "in_progress"
