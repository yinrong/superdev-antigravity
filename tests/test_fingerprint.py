from superdev_agy.fingerprint import compute_tree_fingerprint


def test_fingerprint_changes_on_source_edit_and_ignores_runtime(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    sd = tmp_path / ".superdev"
    sd.mkdir()
    fp1 = compute_tree_fingerprint(tmp_path)

    # Writing runtime artifacts must NOT invalidate fingerprint
    (sd / ".runtime").mkdir()
    (sd / ".runtime" / "stop_state.json").write_text("{}", encoding="utf-8")
    (sd / "council_runs").mkdir()
    (sd / "council_runs" / "latest.json").write_text("{}", encoding="utf-8")
    (sd / "gate_receipt.json").write_text("{}", encoding="utf-8")
    (sd / "events.jsonl").write_text("{}\n", encoding="utf-8")
    (sd / "projection.db").write_bytes(b"sqlite")
    (sd / "status.yml").write_text("project: p\n", encoding="utf-8")
    assert compute_tree_fingerprint(tmp_path) == fp1

    # Editing source file MUST change fingerprint
    (tmp_path / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
    fp2 = compute_tree_fingerprint(tmp_path)
    assert fp2 != fp1
