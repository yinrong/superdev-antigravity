import sys

import yaml

from superdev_agy.evidence import load_gate_receipt
from superdev_agy.gate import GatePipeline


def test_gate_pipeline_from_config_and_receipt(tmp_path):
    sd = tmp_path / ".superdev"
    sd.mkdir()
    cfg = {
        "steps": [
            {"name": "check", "command": [sys.executable, "-c", "print('ok')"], "timeout": 30}
        ]
    }
    (sd / "gate.yml").write_text(yaml.safe_dump(cfg), encoding="utf-8")

    pipe = GatePipeline.from_config(tmp_path)
    res, receipt = pipe.run_and_record(tmp_path)
    assert res.green is True
    assert receipt.green is True
    assert receipt.steps_run == ["check"]
    loaded = load_gate_receipt(sd)
    assert loaded is not None and loaded.tree_fingerprint == receipt.tree_fingerprint

    # Failing step short-circuits to red
    cfg_bad = {
        "steps": [
            {"name": "fail", "command": [sys.executable, "-c", "import sys; print('boom'); sys.exit(2)"]}
        ]
    }
    (sd / "gate.yml").write_text(yaml.safe_dump(cfg_bad), encoding="utf-8")
    res_bad, receipt_bad = GatePipeline.from_config(tmp_path).run_and_record(tmp_path)
    assert res_bad.green is False
    assert receipt_bad.green is False
    assert "[gate:fail]" in res_bad.log_tail
