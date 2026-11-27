import pytest

from superdev_agy.importspec import SpecImportError, import_spec


def test_import_spec_checklist_and_cap(tmp_path):
    spec_dir = tmp_path / "feature-spec"
    spec_dir.mkdir()
    (spec_dir / "plan.md").write_text(
        "- [x] Done already\n- [ ] Build ledger loader\n- [ ] Add Stop hook anti-loop guard\n",
        encoding="utf-8",
    )
    out = tmp_path / ".superdev" / "plan.yml"
    plan = import_spec(spec_dir, out, repo=tmp_path)
    assert len(plan.tasks) == 2
    assert plan.tasks[0].id == "spec-001"
    assert plan.warnings  # < 10 tasks warns without failing

    (spec_dir / "plan.md").write_text("\n".join(f"- [ ] Task {i}" for i in range(6)), encoding="utf-8")
    with pytest.raises(SpecImportError):
        import_spec(spec_dir, out, repo=tmp_path, max_tasks=3)
