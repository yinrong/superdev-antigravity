"""Cross-platform resource guard: process snapshot, over-limit list, overload check, terminate."""

from __future__ import annotations

import csv
import io
import locale
import os
import signal
import subprocess
import sys

ProcessInfo = dict
ACTION_TERMINATE = "terminate"


def _mem_usage_to_mb(text: str) -> float | None:
    digits = text.replace(",", "").replace("K", "").strip()
    try:
        return int(digits) / 1024
    except ValueError:
        return None


def parse_tasklist(text: str) -> list[ProcessInfo]:
    procs: list[ProcessInfo] = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 5:
            continue
        try:
            pid = int(row[1])
        except ValueError:
            continue
        memory_mb = _mem_usage_to_mb(row[4])
        if memory_mb is None:
            continue
        procs.append({"pid": pid, "name": row[0], "memory_mb": memory_mb, "cmdline": ""})
    return procs


def _parse_ps(text: str) -> list[ProcessInfo]:
    procs: list[ProcessInfo] = []
    for line in text.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
            memory_mb = float(parts[2]) / 1024.0
        except ValueError:
            continue
        procs.append({"pid": pid, "name": parts[1], "memory_mb": memory_mb, "cmdline": ""})
    return procs


def snapshot() -> list[ProcessInfo]:
    encoding = locale.getpreferredencoding(False) or "utf-8"
    if sys.platform == "win32":
        result = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True)
        return parse_tasklist(result.stdout.decode(encoding, errors="replace"))
    result = subprocess.run(["ps", "-eo", "pid,comm,rss", "--no-headers"], capture_output=True)
    return _parse_ps(result.stdout.decode(encoding, errors="replace"))


def enforce(snapshot: list[ProcessInfo], mem_limit_mb: float = 8192) -> list[dict]:
    return [
        {"pid": p["pid"], "name": p["name"], "memory_mb": p["memory_mb"], "action": ACTION_TERMINATE}
        for p in snapshot
        if p["memory_mb"] > mem_limit_mb
    ]


def overload(snapshot: list[ProcessInfo], total_mem_mb: float) -> bool:
    used = sum(p["memory_mb"] for p in snapshot)
    free = total_mem_mb - used
    return free * 10 < total_mem_mb


def terminate(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
