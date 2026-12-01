from superdev_agy.check import check_plan, check_project
from superdev_agy.installer import init_project
from superdev_agy.intake import IntakeLedger
from superdev_agy.ledger import Plan, Task, save_plan


def test_check_catches_parallel_file_collision_and_allows_sequential(tmp_path):
    # Concurrent ready tasks sharing a file -> error
    p_bad = Plan(
        project="p",
        owned_prefixes=["src/"],
        tasks=[
            Task(id="T1", title="a", status="ready", files=["src/app.py"], size="small"),
            Task(id="T2", title="b", status="ready", files=["src/app.py"], size="small"),
        ],
    )
    probs = check_plan(p_bad, knowledge_dir=tmp_path)
    assert any("Parallel file ownership collision" in m for m in probs)

    # Sequential (T2 depends_on T1) touching same file -> allowed
    p_seq = Plan(
        project="p",
        owned_prefixes=["src/"],
        tasks=[
            Task(id="T1", title="a", status="in_progress", files=["src/app.py"], size="small"),
            Task(id="T2", title="b", status="ready", files=["src/app.py"], size="small", depends_on=["T1"]),
        ],
    )
    assert check_plan(p_seq, knowledge_dir=tmp_path) == []


def test_check_project_strict_catches_unclassified_intake_and_owned_bounds(tmp_path):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    IntakeLedger(sd / "intake.yml").capture("Pending user note")
    probs = check_project(tmp_path)
    assert any("unclassified intake" in p for p in probs)

    p = Plan(
        project="p",
        mode="strict",
        owned_prefixes=["src/"],
        tasks=[Task(id="T1", title="x", status="ready", files=["outside/a.py"], size="small")],
    )
    save_plan(p, sd / "plan.yml")
    probs2 = check_project(tmp_path)
    assert any("out of bounds" in m for m in probs2)


def test_check_project_enforces_no_handoff_dir_and_branch_only_handoff_md(tmp_path):
    import subprocess

    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    subprocess.run(["git", "init", "-b", "main"], cwd=tmp_path, check=True, capture_output=True)

    # 1. handoff/ directory is always forbidden
    (tmp_path / "handoff").mkdir()
    probs_dir = check_project(tmp_path)
    assert any("Handoff directory is forbidden" in p for p in probs_dir)
    (tmp_path / "handoff").rmdir()

    # 2. HANDOFF.md on main is forbidden
    (sd / "HANDOFF.md").write_text("# temp\n", encoding="utf-8")
    probs_main = check_project(tmp_path)
    assert any("forbidden on branch 'main'" in p for p in probs_main)

    # 3. Switching to a WIP/handoff branch allows temporary HANDOFF.md
    subprocess.run(["git", "checkout", "-b", "handoff/wip-migration"], cwd=tmp_path, check=True, capture_output=True)
    probs_wip = check_project(tmp_path)
    assert not any("Handoff" in p for p in probs_wip)


def test_check_project_enforces_deps_contract_and_zero_secrets(tmp_path):
    init_project(tmp_path, mode="strict", with_plugin=False)
    deps = tmp_path / "deps"
    deps.mkdir()

    # Missing deps/README.md -> flagged
    probs1 = check_project(tmp_path)
    assert any("deps/README.md is missing" in p for p in probs1)

    (deps / "README.md").write_text("# Deps\n", encoding="utf-8")
    assert not any("deps/" in p for p in check_project(tmp_path))

    # Real deps/.env is forbidden
    (deps / ".env").write_text("FEISHU_APP_ID=x\n", encoding="utf-8")
    probs2 = check_project(tmp_path)
    assert any("deps/.env must never exist" in p for p in probs2)
    (deps / ".env").unlink()

    # Hardcoded secret inside deps/.env.example -> flagged
    (deps / ".env.example").write_text("FEISHU_APP_SECRET=AbCdEfGhIjKlMnOpQr123\n", encoding="utf-8")
    probs3 = check_project(tmp_path)
    assert any("hardcoded FEISHU_APP_SECRET" in p for p in probs3)

    # Placeholder value -> clean
    (deps / ".env.example").write_text("FEISHU_APP_SECRET=<your_feishu_app_secret>\n", encoding="utf-8")
    assert not any("deps/" in p for p in check_project(tmp_path))
