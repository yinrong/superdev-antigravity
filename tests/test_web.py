import json
import sys
import urllib.error
import urllib.request

from superdev_agy.beta import BetaLedger
from superdev_agy.council import CouncilRegistry, RoleVerdict
from superdev_agy.events import EventLog
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.gate import GatePipeline, GateStep
from superdev_agy.installer import init_project
from superdev_agy.intake import IntakeLedger
from superdev_agy.principles import PrinciplesRegistry
from superdev_agy.projection import Projection
from superdev_agy.web import DecisionWeb


def test_web_console_endpoints_auth_and_xss_escape(tmp_path):
    sd = init_project(tmp_path, mode="strict", with_plugin=False)
    log = EventLog(sd / "events.jsonl")
    proj = Projection(sd / "projection.db", status_path=sd / "status.yml")
    proj.refresh_all(tmp_path)
    proj.add_decision("DEC-1", "demo", "<script>alert(1)</script>", "log")

    web = DecisionWeb(proj, log, sd / "plan.yml", auth_token="secret-tok")
    server = web.serve(port=0, block=False)
    port = server.server_address[1]
    base = f"http://127.0.0.1:{port}"
    try:
        # Healthz works without auth
        with urllib.request.urlopen(f"{base}/healthz", timeout=5) as r:
            assert json.loads(r.read().decode())["ok"] is True

        # Protected route rejects missing token
        try:
            urllib.request.urlopen(f"{base}/", timeout=5)
            assert False, "Expected 401"
        except urllib.error.HTTPError as e:
            assert e.code == 401

        # Home page escapes HTML XSS
        req = urllib.request.Request(f"{base}/", headers={"Authorization": "Bearer secret-tok"})
        with urllib.request.urlopen(req, timeout=5) as r:
            html_body = r.read().decode("utf-8")
            assert "<script>alert(1)</script>" not in html_body
            assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body

        # POST /api/intake captures new item
        req_in = urllib.request.Request(
            f"{base}/api/intake?token=secret-tok",
            data=json.dumps({"text": "Web UI requested feature"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_in, timeout=5) as r:
            res_in = json.loads(r.read().decode())
            assert res_in["ok"] is True
            assert res_in["item"]["id"] == "IN-001"

        # POST /decide resolves decision and appends event
        req_dec = urllib.request.Request(
            f"{base}/decide?token=secret-tok",
            data=json.dumps({"decision_id": "DEC-1", "choice": "Change strategy", "note": "use X"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_dec, timeout=5) as r:
            res_dec = json.loads(r.read().decode())
            assert res_dec["ok"] is True
            assert res_dec["action"] == "Change strategy"

        # Beta API routes (satisfy strict readiness first)
        IntakeLedger(sd / "intake.yml").classify_and_embed("IN-001", "spec_change", {"doc_path": "README.md"}, tmp_path)
        GatePipeline([GateStep(name="ok", command=[sys.executable, "-c", "print(1)"])]).run_and_record(tmp_path)
        reg = CouncilRegistry(sd)
        reg.record_verdicts(
            [RoleVerdict(role_id=r.id, verdict="PASS", summary="ok") for r in reg.load_roles()],
            compute_tree_fingerprint(tmp_path),
        )
        BetaLedger(sd).send_beta(tmp_path, iteration="i1", version="v1", summary="Init", dry_run=True)
        with urllib.request.urlopen(f"{base}/api/beta?token=secret-tok", timeout=5) as r:
            bdata = json.loads(r.read().decode())
            assert bdata["can_advance_next_phase"] is False
            assert bdata["latest"]["id"] == "BETA-R01"

        PrinciplesRegistry(sd / "principles.yml").upsert_principle(
            tmp_path,
            title="API Check",
            axiom="Always verify endpoints",
            auto_check="README smoke check",
            check_ref="file:AGENTS.md",
        )
        with urllib.request.urlopen(f"{base}/api/principles?token=secret-tok", timeout=5) as r:
            pdata = json.loads(r.read().decode())
            assert len(pdata) == 1 and pdata[0]["id"] == "FP-01"
        with urllib.request.urlopen(f"{base}/api/state?token=secret-tok", timeout=5) as r:
            sdata = json.loads(r.read().decode())
            assert len(sdata["principles"]) == 1

        req_fb = urllib.request.Request(
            f"{base}/api/beta/feedback?token=secret-tok",
            data=json.dumps({"text": "通过"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_fb, timeout=5) as r:
            fb_res = json.loads(r.read().decode())
            assert fb_res["outcome"] == "approved"
    finally:
        server.shutdown()
        server.server_close()
        proj.close()
