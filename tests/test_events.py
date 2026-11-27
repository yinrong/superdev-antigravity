import pytest

from superdev_agy.events import TASK_CREATED, WORKER_IDLE, EventLog


def test_event_log_append_verify_and_tamper_detection(tmp_path):
    log_path = tmp_path / "sub" / "events.jsonl"
    log = EventLog(log_path)
    assert log.verify() == (True, 0)

    e1 = log.append(TASK_CREATED, {"task_id": "T1"})
    e2 = log.append(WORKER_IDLE, {"task_id": "T1"})
    assert len(log) == 2
    assert e2["prev_hash"] == e1["hash"]
    assert log.verify() == (True, 0)

    # Tamper line 1 payload -> verify must detect corruption at position 1
    lines = log_path.read_text(encoding="utf-8").splitlines()
    lines[0] = lines[0].replace("T1", "T9")
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    ok, pos = EventLog(log_path).verify()
    assert not ok
    assert pos == 1


def test_unfired_and_mark_fired(tmp_path):
    log = EventLog(tmp_path / "events.jsonl")
    e1 = log.append(TASK_CREATED, {"id": 1})
    e2 = log.append(WORKER_IDLE, {"id": 2})
    assert [e["event_id"] for e in log.unfired()] == [1, 2]
    assert log.mark_fired(e1["event_id"]) is True
    assert log.mark_fired(e1["event_id"]) is False
    assert [e["event_id"] for e in log.unfired()] == [2]
    with pytest.raises(KeyError):
        log.mark_fired(999)


def test_multi_instance_event_log_preserves_hash_chain(tmp_path):
    p = tmp_path / "events.jsonl"
    log_a = EventLog(p)
    log_a.append(TASK_CREATED, {"id": "A1"})
    log_b = EventLog(p)
    log_b.append(WORKER_IDLE, {"id": "B1"})
    # log_a is an older instance; appending again must sync from disk and preserve chain!
    log_a.append(TASK_CREATED, {"id": "A2"})
    assert len(log_a) == 3
    assert EventLog(p).verify() == (True, 0)
