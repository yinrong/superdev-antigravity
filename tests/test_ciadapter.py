import io
import json
import urllib.request

from superdev_agy.ciadapter import (
    CI_FAILURE,
    CI_PENDING,
    CI_SUCCESS,
    VERDICT_FEEDBACK,
    VERDICT_GREEN,
    VERDICT_WAIT,
    CIAdapter,
    CIStatus,
    GithubCIWatch,
    GitlabCIWatch,
)
from superdev_agy.events import EventLog


def test_ci_adapter_dedup_and_watches(tmp_path, monkeypatch):
    log = EventLog(tmp_path / "events.jsonl")
    states = [CIStatus(CI_PENDING), CIStatus(CI_FAILURE, "fail tail"), CIStatus(CI_FAILURE, "fail tail"), CIStatus(CI_SUCCESS)]
    adapter = CIAdapter(lambda: states.pop(0))

    assert adapter.poll_once("mr/1", log) == VERDICT_WAIT
    assert adapter.poll_once("mr/1", log) == VERDICT_FEEDBACK
    assert adapter.poll_once("mr/1", log) == VERDICT_FEEDBACK
    assert adapter.poll_once("mr/1", log) == VERDICT_GREEN
    assert len(log) == 2  # duplicate failure state suppressed

    class _FakeResp:
        def __init__(self, payload):
            self._b = json.dumps(payload).encode("utf-8")

        def read(self):
            return self._b

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=30: _FakeResp({"workflow_runs": [{"id": 10, "status": "completed", "conclusion": "success"}]}),
    )
    assert GithubCIWatch("o/r", "main").check().state == CI_SUCCESS

    monkeypatch.setattr(
        urllib.request,
        "urlopen",
        lambda req, timeout=30: _FakeResp([{"id": 22, "status": "failed"}]),
    )
    assert GitlabCIWatch(1, "main").check().state == CI_FAILURE
