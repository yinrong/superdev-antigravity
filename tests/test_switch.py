import json
import os
import pytest

from superdev_agy.cli import main as cli_main
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.installer import init_project
from superdev_agy.switch import (
    GLOBAL_CONFIG_ENV,
    get_switch_status,
    is_superdev_enabled,
    load_global_switch,
    set_global_switch,
    set_project_switch,
)


def _clear_switch_env(monkeypatch):
    monkeypatch.delenv("SUPERDEV_DISABLED", raising=False)
    monkeypatch.delenv("SUPERDEV_ENABLED", raising=False)


def test_switch_defaults_and_global_project_precedence(tmp_path, monkeypatch):
    _clear_switch_env(monkeypatch)
    cfg_path = tmp_path / "global_switch.json"
    monkeypatch.setenv(GLOBAL_CONFIG_ENV, str(cfg_path))
    repo = init_project(tmp_path / "repo", mode="strict", with_plugin=False).parent

    # Missing global config -> built-in enabled default
    enabled, reason = is_superdev_enabled(repo)
    assert enabled is True
    assert reason == "default:enabled"

    # Global off disables repo, unless repo explicitly opts in via .superdev/enabled
    set_global_switch(False)
    enabled, reason = is_superdev_enabled(repo)
    assert enabled is False
    assert reason == "global:default_enabled=false"

    set_project_switch(repo, "on")
    enabled, reason = is_superdev_enabled(repo)
    assert enabled is True
    assert reason == "project:.superdev/enabled"

    # Auto removes per-project sentinel and inherits global off again
    assert set_project_switch(repo, "auto") is None
    assert not (repo / ".superdev" / "enabled").exists()
    enabled, reason = is_superdev_enabled(repo)
    assert enabled is False
    assert reason == "global:default_enabled=false"

    # Global on enables repo, unless repo disables via .superdev/disabled
    set_global_switch(True)
    enabled, reason = is_superdev_enabled(repo)
    assert enabled is True
    assert reason == "global:default_enabled=true"

    set_project_switch(repo, "off")
    enabled, reason = is_superdev_enabled(repo)
    assert enabled is False
    assert reason == "project:.superdev/disabled"


def test_switch_env_overrides_all_layers(tmp_path, monkeypatch):
    _clear_switch_env(monkeypatch)
    cfg_path = tmp_path / "global_switch.json"
    monkeypatch.setenv(GLOBAL_CONFIG_ENV, str(cfg_path))
    repo = init_project(tmp_path / "repo", mode="strict", with_plugin=False).parent

    # Env SUPERDEV_DISABLED=1 beats .superdev/enabled
    set_project_switch(repo, "on")
    monkeypatch.setenv("SUPERDEV_DISABLED", "1")
    assert is_superdev_enabled(repo) == (False, "env:SUPERDEV_DISABLED")
    monkeypatch.delenv("SUPERDEV_DISABLED")

    # Env SUPERDEV_ENABLED=0 beats global on
    set_project_switch(repo, "auto")
    set_global_switch(True)
    monkeypatch.setenv("SUPERDEV_ENABLED", "0")
    assert is_superdev_enabled(repo) == (False, "env:SUPERDEV_ENABLED=0")

    # Env SUPERDEV_ENABLED=1 beats .superdev/disabled and global off
    set_global_switch(False)
    set_project_switch(repo, "off")
    monkeypatch.setenv("SUPERDEV_ENABLED", "1")
    assert is_superdev_enabled(repo) == (True, "env:SUPERDEV_ENABLED=1")


def test_corrupt_global_config_falls_back_safely_and_fingerprint_unchanged(tmp_path, monkeypatch):
    _clear_switch_env(monkeypatch)
    cfg_path = tmp_path / "bad_global.json"
    cfg_path.write_text("{broken json", encoding="utf-8")
    monkeypatch.setenv(GLOBAL_CONFIG_ENV, str(cfg_path))
    assert load_global_switch() == {"default_enabled": True, "default_mode": "auto"}

    cfg_path.write_text('["not-a-dict"]', encoding="utf-8")
    assert load_global_switch() == {"default_enabled": True, "default_mode": "auto"}

    repo = init_project(tmp_path / "fp_repo", mode="strict", with_plugin=False).parent
    (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
    fp_base = compute_tree_fingerprint(repo)

    set_project_switch(repo, "off")
    assert compute_tree_fingerprint(repo) == fp_base
    set_project_switch(repo, "on")
    assert compute_tree_fingerprint(repo) == fp_base
    set_project_switch(repo, "auto")
    assert compute_tree_fingerprint(repo) == fp_base


def test_invalid_project_switch_state_raises(tmp_path):
    with pytest.raises(ValueError, match="Invalid project switch state"):
        set_project_switch(tmp_path, "maybe")


def test_cli_switch_commands_and_status_json(tmp_path, monkeypatch, capsys):
    _clear_switch_env(monkeypatch)
    cfg_path = tmp_path / "cli_global.json"
    monkeypatch.setenv(GLOBAL_CONFIG_ENV, str(cfg_path))
    repo = tmp_path / "plain_repo"
    repo.mkdir()

    # Global off via CLI
    assert cli_main(["switch", "off", "--global"]) == 0
    assert cli_main(["switch", "status", "--project", str(repo), "--json"]) == 0
    st = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert st["enabled"] is False
    assert st["global_default"] is False

    # --global auto is rejected cleanly
    assert cli_main(["switch", "auto", "--global"]) == 1

    # Project opt-in via CLI works even before init
    assert cli_main(["switch", "on", "--project", str(repo)]) == 0
    assert get_switch_status(repo)["enabled"] is True

    # Project off -> status json
    assert cli_main(["switch", "off", "--project", str(repo)]) == 0
    assert cli_main(["switch", "status", "--project", str(repo), "--json"]) == 0
    st2 = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert st2["enabled"] is False
    assert st2["project_override"] == "off"

    # Global on + project auto -> enabled
    assert cli_main(["switch", "on", "--global"]) == 0
    assert cli_main(["switch", "auto", "--project", str(repo)]) == 0
    assert cli_main(["switch", "status", "--project", str(repo), "--json"]) == 0
    st3 = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert st3["enabled"] is True
    assert st3["project_override"] == "auto"
