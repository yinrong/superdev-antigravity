"""Project scaffolder (`init`) and native Antigravity plugin installer (`install-plugin`)."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import yaml

from superdev_agy.ledger import Plan, Task, atomic_write, resolve_project_roots, save_plan, init_last_green
from superdev_agy.rules import RulesRegistry

__all__ = ["locate_plugin_source", "locate_workflows_source", "init_project", "install_plugin"]


def _repo_source_root() -> Path:
    return Path(__file__).resolve().parent.parent


def locate_plugin_source() -> Path:
    pkg_bundled = Path(__file__).resolve().parent / "_bundled_plugin"
    if (pkg_bundled / "plugin.json").is_file():
        return pkg_bundled
    repo_plugin = _repo_source_root() / "plugin"
    if (repo_plugin / "plugin.json").is_file():
        return repo_plugin
    raise FileNotFoundError("Could not locate superdev-antigravity plugin assets")


def locate_workflows_source() -> Path:
    pkg_bundled = Path(__file__).resolve().parent / "_bundled_workflows"
    if pkg_bundled.is_dir():
        return pkg_bundled
    repo_wf = _repo_source_root() / "workflows"
    if repo_wf.is_dir():
        return repo_wf
    raise FileNotFoundError("Could not locate superdev-antigravity workflow scripts")


def init_project(
    target_dir: str | Path,
    *,
    mode: str = "strict",
    project_name: str | None = None,
    with_plugin: bool = True,
    pin_python: bool = True,
) -> Path:
    """Scaffold `.superdev/` ledger, gate, council, rules, intake, ufb, and optional plugin."""
    repo_root = Path(target_dir).resolve()
    repo_root.mkdir(parents=True, exist_ok=True)
    sd_dir = repo_root / ".superdev"
    sd_dir.mkdir(parents=True, exist_ok=True)

    name = project_name or repo_root.name or "my-project"
    plan_path = sd_dir / "plan.yml"
    if not plan_path.exists():
        plan = Plan(
            project=name,
            kind="antigravity-project",
            version="0.1.0",
            mode=mode,
            modules=[{"repo": ".", "max_workers": 4}],
            tasks=[
                Task(
                    id="T01-bootstrap",
                    title="Initial project scaffolding and baseline regression",
                    status="ready",
                    files=[".superdev/plan.yml"],
                    size="small",
                )
            ],
        )
        save_plan(plan, plan_path)

    init_last_green(sd_dir)

    gate_path = sd_dir / "gate.yml"
    if not gate_path.exists():
        gate_cfg = {
            "steps": [
                {"name": "test", "command": ["python", "-m", "pytest", "-q"], "timeout": 120}
            ]
        }
        atomic_write(gate_path, yaml.safe_dump(gate_cfg, sort_keys=False, allow_unicode=True))

    council_path = sd_dir / "council.yml"
    if not council_path.exists():
        council_cfg = {
            "roles": [
                {
                    "id": "architecture-and-security-critic",
                    "title": "Architecture & Security Critic",
                    "prompt": "Audit the current diff and test suite for architecture boundaries, edge cases, and security/PII safety.",
                    "veto": True,
                    "required": True,
                    "required_artifacts": [],
                    "model_tier": "inherit",
                }
            ]
        }
        atomic_write(council_path, yaml.safe_dump(council_cfg, sort_keys=False, allow_unicode=True))

    for fname, empty_obj in (
        ("intake.yml", {"items": []}),
        ("ufb.yml", {"items": []}),
        ("rules.yml", {"rules": []}),
        ("kb.yml", {"worked": [], "pitfall": []}),
        ("beta.yml", {"rounds": []}),
    ):
        p = sd_dir / fname
        if not p.exists():
            atomic_write(p, yaml.safe_dump(empty_obj, sort_keys=False, allow_unicode=True))

    RulesRegistry(sd_dir / "rules.yml").sync_to_agents_md(repo_root / "AGENTS.md")

    if with_plugin:
        install_plugin(target_dir=repo_root, pin_python=pin_python)

    return sd_dir


def install_plugin(
    target_dir: str | Path | None = None,
    *,
    global_install: bool = False,
    pin_python: bool = True,
) -> Path:
    """Install the native Antigravity plugin into `<repo>/.agents/plugins/superdev-antigravity` or `~/.gemini/config/plugins/superdev-antigravity`."""
    src = locate_plugin_source()
    if global_install:
        dest = Path.home() / ".gemini" / "config" / "plugins" / "superdev-antigravity"
    else:
        base = Path(target_dir or ".").resolve()
        dest = base / ".agents" / "plugins" / "superdev-antigravity"

    if dest.exists():
        shutil.rmtree(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(src, dest)

    # Also copy native workflow scripts alongside the plugin for easy reference
    wf_src = locate_workflows_source()
    wf_dest = dest / "workflows"
    if wf_src.is_dir():
        shutil.copytree(wf_src, wf_dest)

    hooks_file = dest / "hooks.json"
    if hooks_file.is_file() and pin_python:
        data = json.loads(hooks_file.read_text(encoding="utf-8"))
        py_exe = f'"{sys.executable}"'
        raw = json.dumps(data, ensure_ascii=False)
        raw = raw.replace('"python -m superdev_agy.agy_hooks', f'"{py_exe} -m superdev_agy.agy_hooks')
        # Avoid double-escaping quotes inside command string by formatting cleanly
        hooks_obj = json.loads(raw)

        def _rewrite(obj: object) -> object:
            if isinstance(obj, dict):
                return {k: _rewrite(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_rewrite(x) for x in obj]
            if isinstance(obj, str) and " -m superdev_agy.agy_hooks " in obj:
                event = obj.split(" -m superdev_agy.agy_hooks ", 1)[1]
                return f'"{sys.executable}" -m superdev_agy.agy_hooks {event}'
            return obj

        hooks_obj = _rewrite(data)
        atomic_write(hooks_file, json.dumps(hooks_obj, indent=2, ensure_ascii=False))

    return dest
