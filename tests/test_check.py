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
