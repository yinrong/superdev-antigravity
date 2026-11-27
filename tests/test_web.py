import json
import urllib.error
import urllib.request

from superdev_agy.events import EventLog
from superdev_agy.installer import init_project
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
    finally:
        server.shutdown()
        server.server_close()
        proj.close()
