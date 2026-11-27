"""CI adapter: watch GitHub Actions or GitLab CI and feed red/green back into EventLog."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from superdev_agy.events import ALL_GREEN, ROUND_RED, EventLog
from superdev_agy.redgreen import tail_lines

__all__ = [
    "CI_PENDING",
    "CI_SUCCESS",
    "CI_FAILURE",
    "VERDICT_GREEN",
    "VERDICT_FEEDBACK",
    "VERDICT_WAIT",
    "CIStatus",
    "CIAdapter",
    "GithubCIWatch",
    "GitlabCIWatch",
]

CI_PENDING = "pending"
CI_SUCCESS = "success"
CI_FAILURE = "failure"

VERDICT_GREEN = "green"
VERDICT_FEEDBACK = "feedback"
VERDICT_WAIT = "wait"


@dataclass(frozen=True)
class CIStatus:
    state: str
    log_tail: str = ""


class CIAdapter:
    def __init__(self, watch: Callable[[], CIStatus]):
        self.watch = watch
        self._last_state: dict[str, str] = {}

    def poll_once(self, mr_url: str, event_log: EventLog) -> str:
        status = self.watch()
        state = status.state
        if state in (CI_SUCCESS, CI_FAILURE) and self._last_state.get(mr_url) != state:
            if state == CI_SUCCESS:
                event_log.append(ALL_GREEN, {"mr_url": mr_url})
            else:
                event_log.append(
                    ROUND_RED, {"mr_url": mr_url, "log_tail": tail_lines(status.log_tail)}
                )
        self._last_state[mr_url] = state
        if state == CI_SUCCESS:
            return VERDICT_GREEN
        if state == CI_FAILURE:
            return VERDICT_FEEDBACK
        return VERDICT_WAIT


def _get_json(url: str, headers: dict[str, str]) -> Any:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


class GithubCIWatch:
    def __init__(
        self,
        repo: str,
        branch: str,
        token: str | None = None,
        api_base: str = "https://api.github.com",
    ):
        self.repo = repo
        self.branch = branch
        self.token = token
        self.api_base = api_base.rstrip("/")

    def check(self) -> CIStatus:
        url = (
            f"{self.api_base}/repos/{self.repo}/actions/runs"
            f"?branch={urllib.parse.quote(self.branch, safe='')}&per_page=1"
        )
        headers = {"Accept": "application/vnd.github+json"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            data = _get_json(url, headers)
        except urllib.error.HTTPError as e:
            return CIStatus(CI_FAILURE, log_tail=f"GitHub API HTTP {e.code}: {url}")
        runs = data.get("workflow_runs") or [] if isinstance(data, dict) else []
        if not runs:
            return CIStatus(CI_PENDING, log_tail=f"branch {self.branch} has no workflow run")
        run = runs[0]
        if run.get("status") != "completed":
            return CIStatus(CI_PENDING, log_tail=f"run {run.get('id')} status={run.get('status')}")
        conclusion = run.get("conclusion")
        state = CI_SUCCESS if conclusion == "success" else CI_FAILURE
        return CIStatus(state, log_tail=f"run {run.get('id')} conclusion={conclusion}")


class GitlabCIWatch:
    _FAILURE_STATES = frozenset({"failed", "canceled", "cancelled"})

    def __init__(
        self,
        project_id: str | int,
        ref: str,
        base_url: str = "https://gitlab.com/api/v4",
        token: str | None = None,
    ):
        self.project_id = project_id
        self.ref = ref
        self.base_url = base_url.rstrip("/")
        self.token = token

    def check(self) -> CIStatus:
        url = (
            f"{self.base_url}/projects/{urllib.parse.quote(str(self.project_id), safe='')}"
            f"/pipelines?ref={urllib.parse.quote(self.ref, safe='')}&per_page=1"
        )
        headers: dict[str, str] = {}
        if self.token:
            headers["PRIVATE-TOKEN"] = self.token
        try:
            pipelines = _get_json(url, headers)
        except urllib.error.HTTPError as e:
            return CIStatus(CI_FAILURE, log_tail=f"GitLab API HTTP {e.code}: {url}")
        if not isinstance(pipelines, list) or not pipelines:
            return CIStatus(CI_PENDING, log_tail=f"ref {self.ref} has no pipeline")
        pipeline = pipelines[0]
        state = str(pipeline.get("status") or "")
        tail = f"pipeline {pipeline.get('id')} status={state}"
        if state == "success":
            return CIStatus(CI_SUCCESS, log_tail=tail)
        if state in self._FAILURE_STATES:
            return CIStatus(CI_FAILURE, log_tail=tail)
        return CIStatus(CI_PENDING, log_tail=tail)
