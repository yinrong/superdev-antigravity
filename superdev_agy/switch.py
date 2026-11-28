"""Global, per-project, and env/session trigger switch for superdev-antigravity.

Precedence (highest to lowest):
1. Environment variables: ``SUPERDEV_DISABLED=1`` / ``SUPERDEV_ENABLED=0|1``
2. Per-project sentinels: ``.superdev/disabled`` or ``.superdev/enabled``
3. Global config file: ``~/.gemini/config/superdev-antigravity.json`` (or ``SUPERDEV_GLOBAL_CONFIG``)
4. Built-in default: enabled (``True``)
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from superdev_agy.ledger import atomic_write

__all__ = [
    "GLOBAL_CONFIG_ENV",
    "global_config_path",
    "load_global_switch",
    "is_superdev_enabled",
    "get_switch_status",
    "set_global_switch",
    "set_project_switch",
]

GLOBAL_CONFIG_ENV = "SUPERDEV_GLOBAL_CONFIG"
_TRUTHY = frozenset({"1", "true", "yes", "on"})
_FALSY = frozenset({"0", "false", "no", "off"})


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def global_config_path(override: str | Path | None = None) -> Path:
    """Return the global superdev-antigravity switch configuration path."""
    if override is not None:
        return Path(override).expanduser()
    env_path = os.environ.get(GLOBAL_CONFIG_ENV, "").strip()
    if env_path:
        return Path(env_path).expanduser()
    return Path.home() / ".gemini" / "config" / "superdev-antigravity.json"


def load_global_switch(path: str | Path | None = None) -> dict[str, Any]:
    """Load the global switch JSON configuration safely, falling back to enabled defaults."""
    cfg_path = global_config_path(path)
    defaults: dict[str, Any] = {"default_enabled": True, "default_mode": "auto"}
    if not cfg_path.is_file():
        return defaults
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return defaults
    if not isinstance(data, dict):
        return defaults
    default_enabled = data.get("default_enabled")
    if not isinstance(default_enabled, bool):
        default_enabled = True
    default_mode = data.get("default_mode")
    if not isinstance(default_mode, str) or not default_mode.strip():
        default_mode = "auto"
    out = dict(data)
    out["default_enabled"] = default_enabled
    out["default_mode"] = default_mode
    return out


def _env_override() -> tuple[bool, str, str] | None:
    raw_dis = os.environ.get("SUPERDEV_DISABLED", "").strip().lower()
    if raw_dis in _TRUTHY:
        return False, "env:SUPERDEV_DISABLED", "off"
    raw_en = os.environ.get("SUPERDEV_ENABLED", "").strip().lower()
    if raw_en in _FALSY:
        return False, "env:SUPERDEV_ENABLED=0", "off"
    if raw_en in _TRUTHY:
        return True, "env:SUPERDEV_ENABLED=1", "on"
    return None


def _project_sd_dir(repo_root: str | Path) -> Path:
    p = Path(repo_root).resolve()
    return p if p.name == ".superdev" else (p / ".superdev")


def _project_override(repo_root: str | Path | None) -> str:
    if repo_root is None:
        return "auto"
    sd_dir = _project_sd_dir(repo_root)
    if (sd_dir / "disabled").exists():
        return "off"
    if (sd_dir / "enabled").exists():
        return "on"
    return "auto"


def is_superdev_enabled(
    repo_root: str | Path | None = None,
    *,
    global_config: str | Path | None = None,
) -> tuple[bool, str]:
    """Return ``(enabled, reason)`` evaluating env, project sentinels, and global config."""
    env_res = _env_override()
    if env_res is not None:
        return env_res[0], env_res[1]

    proj_state = _project_override(repo_root)
    if proj_state == "off":
        return False, "project:.superdev/disabled"
    if proj_state == "on":
        return True, "project:.superdev/enabled"

    cfg_path = global_config_path(global_config)
    cfg = load_global_switch(cfg_path)
    if cfg["default_enabled"] is False:
        return False, "global:default_enabled=false"
    if cfg_path.is_file():
        return True, "global:default_enabled=true"
    return True, "default:enabled"


def get_switch_status(
    repo_root: str | Path | None = None,
    *,
    global_config: str | Path | None = None,
) -> dict[str, Any]:
    """Return structured switch status across env, project, and global layers."""
    enabled, reason = is_superdev_enabled(repo_root, global_config=global_config)
    env_res = _env_override()
    cfg_path = global_config_path(global_config)
    cfg = load_global_switch(cfg_path)
    return {
        "enabled": enabled,
        "reason": reason,
        "env_override": env_res[2] if env_res is not None else None,
        "project_override": _project_override(repo_root),
        "global_default": bool(cfg["default_enabled"]),
        "global_config_path": cfg_path.as_posix(),
    }


def set_global_switch(enabled: bool, *, path: str | Path | None = None) -> Path:
    """Persist global default switch to ``~/.gemini/config/superdev-antigravity.json``."""
    cfg_path = global_config_path(path)
    payload = {
        "default_enabled": bool(enabled),
        "default_mode": "auto",
        "updated_at": _utc_now(),
    }
    atomic_write(cfg_path, json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    return cfg_path


def set_project_switch(repo_root: str | Path, state: str) -> Path | None:
    """Set per-project switch sentinel (``'on'``, ``'off'``, or ``'auto'``)."""
    normalized = state.strip().lower()
    if normalized not in ("on", "off", "auto"):
        raise ValueError(f"Invalid project switch state {state!r}; expected 'on', 'off', or 'auto'")
    sd_dir = _project_sd_dir(repo_root)
    dis_file = sd_dir / "disabled"
    en_file = sd_dir / "enabled"

    if normalized == "auto":
        for p in (dis_file, en_file):
            if p.exists():
                p.unlink()
        return None

    sd_dir.mkdir(parents=True, exist_ok=True)
    if normalized == "off":
        if en_file.exists():
            en_file.unlink()
        atomic_write(dis_file, f"disabled_at: {_utc_now()}\n")
        return dis_file

    if dis_file.exists():
        dis_file.unlink()
    atomic_write(en_file, f"enabled_at: {_utc_now()}\n")
    return en_file
