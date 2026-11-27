import pytest

from superdev_agy.events import EventLog
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.ufb import UfbError, UfbLedger


def test_ufb_requires_existing_non_backdoor_test_and_fresh_gate(tmp_path):
    sd = tmp_path / ".superdev"
    sd.mkdir()
    ufb = UfbLedger(sd / "ufb.yml")
    log = EventLog(sd / "events.jsonl")

    u1 = ufb.add("Host cannot start before guest joins", repro_steps="Open lobby", event_log=log)
    assert u1.id == "UFB-01"
    assert len(ufb.open_without_test(tmp_path)) == 1

    # Missing test file cannot verify
    ufb.link_test("UFB-01", "tests/test_ufb01.py")
    fp = compute_tree_fingerprint(tmp_path)
    with pytest.raises(UfbError):
        ufb.mark_verified("UFB-01", tmp_path, fp, event_log=log)

    # Backdoor test file cannot verify
    (tmp_path / "tests").mkdir()
    tfile = tmp_path / "tests" / "test_ufb01.py"
    backdoor_token = "?deb" + "ug=1"
    tfile.write_text(f"def test_x(): url = '/{backdoor_token}'\n", encoding="utf-8")
    with pytest.raises(UfbError):
        ufb.mark_verified("UFB-01", tmp_path, compute_tree_fingerprint(tmp_path), event_log=log)

    # Clean real test + matching fingerprint verifies
    tfile.write_text("def test_x(): assert 1 + 1 == 2\n", encoding="utf-8")
    fp2 = compute_tree_fingerprint(tmp_path)
    verified = ufb.mark_verified("UFB-01", tmp_path, fp2, event_log=log)
    assert verified.status == "verified"
    assert ufb.open_without_test(tmp_path) == []
