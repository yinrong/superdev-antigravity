from superdev_agy.evidence import (
    GateReceipt,
    save_gate_receipt,
    scan_backdoors,
    verify_evidence,
)
from superdev_agy.fingerprint import compute_tree_fingerprint


def test_scan_backdoors_and_verify_evidence(tmp_path):
    sd = tmp_path / ".superdev"
    sd.mkdir()
    tests_dir = tmp_path / "tests"
    tests_dir.mkdir()
    bad_file = tests_dir / "test_e2e.spec.mjs"
    tok1 = "?deb" + "ug=1"
    tok2 = "bypass_" + "auth"
    bad_file.write_text(f"await page.goto('/{tok1}'); // {tok2}\n", encoding="utf-8")

    hits = scan_backdoors([bad_file])
    assert len(hits) == 2

    fp = compute_tree_fingerprint(tmp_path)
    save_gate_receipt(
        sd,
        GateReceipt(green=True, tree_fingerprint=fp, steps_run=["unit"], mock_only=True),
    )

    ok_any, _ = verify_evidence(tmp_path, require_real=False)
    assert ok_any is True

    ok_real, msg_real = verify_evidence(tmp_path, require_real=True)
    assert ok_real is False
    assert "mock_only" in msg_real

    # Missing artifact fails
    save_gate_receipt(
        sd,
        GateReceipt(green=True, tree_fingerprint=fp, steps_run=["e2e"], mock_only=False),
    )
    ok_art, msg_art = verify_evidence(tmp_path, required_artifacts=["shot.png"], require_real=True)
    assert ok_art is False
    assert "shot.png" in msg_art

    # Source mutation invalidates fingerprint
    (tmp_path / "app.py").write_text("x = 1\n", encoding="utf-8")
    ok_stale, msg_stale = verify_evidence(tmp_path)
    assert ok_stale is False
    assert "stale" in msg_stale
