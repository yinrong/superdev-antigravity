import pytest

from superdev_agy.ledger import (
    LedgerError,
    Plan,
    Task,
    init_last_green,
    load_bigdev_plan,
    load_plan,
    load_status,
    save_plan,
    set_mode,
    update_task_status,
    validate_basic,
)


def test_plan_round_trip_and_mode_switch(tmp_path):
    p = tmp_path / ".superdev" / "plan.yml"
    plan = Plan(
        project="demo",
        mode="explore",
        owned_prefixes=["src/", "tests/"],
        modules=[{"repo": ".", "max_workers": 2}],
        tasks=[Task(id="T1", title="Init", status="ready", files=["src/a.py"], size="small")],
    )
    save_plan(plan, p)
    loaded = load_plan(p)
    assert loaded.mode == "explore"
    assert loaded.owned_prefixes == ["src/", "tests/"]
    validate_basic(loaded)

    updated = set_mode(p, "strict")
    assert updated.mode == "strict"

    update_task_status(p, "T1", "assigned")
    assert load_plan(p).tasks[0].status == "assigned"


def test_invalid_mode_or_status_raises(tmp_path):
    p = tmp_path / "plan.yml"
    save_plan(Plan(project="p", tasks=[Task(id="T1", title="a", status="ready")]), p)
    with pytest.raises(LedgerError):
        set_mode(p, "unknown")
    with pytest.raises(LedgerError):
        update_task_status(p, "T1", "nonexistent")


def test_bigdev_compat_and_init_last_green(tmp_path):
    legacy = tmp_path / "bigdev.yml"
    legacy.write_text(
        "module: legacy-mod\ntasks:\n  - id: B1\n    objective: old task\n    status: 待办\n    extra_field: 1\n",
        encoding="utf-8",
    )
    plan = load_bigdev_plan(legacy)
    assert plan.project == "legacy-mod"
    assert plan.tasks[0].status == "ready"
    assert plan.compat_notes

    sd = tmp_path / ".superdev"
    sd.mkdir()
    lg = init_last_green(sd)
    assert lg == "unverified"
    assert load_status(sd / "status.yml")["modules"][0]["last_green"] == "unverified"
