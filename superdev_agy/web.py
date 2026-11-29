"""Web decision & information-flow console (pure stdlib HTTP, SO_REUSEADDR, token auth, XSS-safe)."""

from __future__ import annotations

import hmac
import html
import json
import sqlite3
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from superdev_agy.beta import BetaError, BetaLedger
from superdev_agy.council import CouncilRegistry
from superdev_agy.events import EXPERT_DECIDED, EventLog
from superdev_agy.intake import IntakeLedger
from superdev_agy.ledger import resolve_project_roots
from superdev_agy.principles import PrinciplesRegistry
from superdev_agy.projection import Projection
from superdev_agy.ufb import UfbLedger

DEFAULT_PORT = 6010
HOST = "127.0.0.1"
CONTEXT_PREVIEW = 200

KANBAN_COLUMNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Todo", ("draft", "ready", "assigned", "paused")),
    ("In progress", ("in_progress",)),
    ("Awaiting evidence", ("evidence_wait", "gating")),
    ("Stuck", ("stuck", "escalated")),
    ("Merged", ("merged", "done")),
)
DONE_STATUSES = ("merged", "done")

_STYLE = """\
body{font-family:system-ui,sans-serif;max-width:1180px;margin:18px auto;padding:0 14px;color:#111827;background:#f9fafb}
h1,h2{margin:14px 0 8px}
.banner{background:#b45309;color:#fff;padding:10px 14px;border-radius:8px;font-size:17px;font-weight:600}
.bar{background:#e5e7eb;border-radius:6px;height:14px;margin:6px 0 16px}
.fill{background:#16a34a;height:14px;border-radius:6px}
.kanban{display:flex;gap:10px;margin-bottom:18px}
.col{flex:1;background:#eef2f7;border-radius:8px;padding:8px;min-width:0}
.col h3{margin:2px 0 8px;font-size:14px;border-bottom:2px solid #cbd5e1;padding-bottom:4px}
.card{background:#fff;border:1px solid #d1d5db;border-radius:6px;padding:6px;margin-bottom:6px;font-size:13px;word-break:break-word}
.status{color:#6b7280;margin-left:4px}
.red{color:#dc2626;margin-left:4px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:12px}
.panel{background:#fff;border:1px solid #d1d5db;border-radius:8px;padding:12px}
.decision{border:1px solid #d1d5db;border-radius:8px;padding:10px;margin:8px 0;background:#fff}
.decision pre{white-space:pre-wrap;background:#f3f4f6;padding:6px;border-radius:6px}
.badge{display:inline-block;padding:2px 7px;border-radius:10px;font-size:12px;font-weight:600;background:#e5e7eb}
.pass{background:#dcfce7;color:#166534}.fail{background:#fee2e2;color:#991b1b}.warn{background:#fef3c7;color:#92400e}
"""


class _ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def _card(task: dict) -> str:
    red = f'<span class="red">red {task["red_count"]}</span>' if (task["red_count"] or 0) > 0 else ""
    engine = f'<span class="engine">@{html.escape(str(task["engine"]))}</span>' if task["engine"] else ""
    return (
        '<div class="card">'
        f'<b>{html.escape(str(task["task_id"]))}</b>{engine}'
        f'<span class="status">{html.escape(str(task["status"]))}</span>{red}'
        "</div>"
    )


class DecisionWeb:
    """Wraps Projection, EventLog, Intake, UFB, and Council into a localhost HTTP board."""

    def __init__(
        self,
        projection: Projection,
        event_log: EventLog,
        ledger_plan_path: str | Path,
        auth_token: str | None = None,
    ):
        self.projection = projection
        self.event_log = event_log
        self.ledger_plan_path = Path(ledger_plan_path)
        self.repo_root, self.superdev_dir = resolve_project_roots(self.ledger_plan_path.parent)
        self.auth_token = auth_token
        self._db_lock = threading.Lock()
        self._swap_to_threadsafe_conn()
        self._server: ThreadingHTTPServer | None = None

    def _swap_to_threadsafe_conn(self) -> None:
        conn = sqlite3.connect(self.projection.db_path, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        self.projection.conn.close()
        self.projection.conn = conn

    def _tasks(self) -> list[dict]:
        with self._db_lock:
            rows = self.projection.conn.execute(
                "SELECT task_id, status, red_count, engine FROM tasks ORDER BY task_id"
            ).fetchall()
        return [dict(r) for r in rows]

    def _waiting_decisions(self) -> list[dict]:
        with self._db_lock:
            return self.projection.pending_decisions()

    def _tasks_payload(self) -> list[dict]:
        return [
            {"id": t["task_id"], "status": t["status"], "red_count": t["red_count"], "engine": t["engine"]}
            for t in self._tasks()
        ]

    def _decisions_payload(self) -> list[dict]:
        return [
            {
                "id": d["decision_id"],
                "question": d["question"],
                "context_report": (d["context_report"] or "")[:CONTEXT_PREVIEW],
            }
            for d in self._waiting_decisions()
        ]

    def _intake_payload(self) -> list[dict]:
        return [it.to_dict() for it in IntakeLedger(self.superdev_dir / "intake.yml").load()]

    def _ufb_payload(self) -> list[dict]:
        return [it.to_dict() for it in UfbLedger(self.superdev_dir / "ufb.yml").load()]

    def _council_payload(self) -> dict[str, Any]:
        reg = CouncilRegistry(self.superdev_dir)
        status = reg.evaluate_freshness(self.repo_root)
        return {
            "ok": status.ok,
            "fingerprint": status.fingerprint,
            "reason": status.reason,
            "roles": [r.to_dict() for r in reg.load_roles()],
            "latest_run": reg.load_latest_run(),
        }

    def _beta_payload(self) -> dict[str, Any]:
        ledger = BetaLedger(self.superdev_dir)
        can_adv, adv_reason = ledger.can_advance_next_phase()
        latest = ledger.latest_round()
        return {
            "can_advance_next_phase": can_adv,
            "gate_reason": adv_reason,
            "latest": latest.to_dict() if latest else None,
            "rounds": [r.to_dict() for r in ledger.load()],
        }

    def _principles_payload(self) -> list[dict[str, Any]]:
        return [p.to_dict() for p in PrinciplesRegistry(self.superdev_dir / "principles.yml").load()]

    def _render_home(self) -> str:
        pending = self._waiting_decisions()
        tasks = self._tasks()
        intake = self._intake_payload()
        ufbs = self._ufb_payload()
        council = self._council_payload()
        beta = self._beta_payload()

        total = len(tasks)
        done = sum(1 for t in tasks if t["status"] in DONE_STATUSES)
        pct = round(done * 100 / total) if total else 0
        column_of = {s: name for name, statuses in KANBAN_COLUMNS for s in statuses}
        columns = []
        for name, _ in KANBAN_COLUMNS:
            cards = "".join(_card(t) for t in tasks if column_of.get(t["status"], "Todo") == name)
            columns.append(f'<div class="col"><h3>{name}</h3>{cards}</div>')

        decisions_html = "".join(
            f'<div class="decision"><b>{html.escape(str(d["decision_id"]))}</b>'
            f'<p>{html.escape(str(d["question"]))}</p>'
            f"<pre>{html.escape((d['context_report'] or '')[:CONTEXT_PREVIEW])}</pre></div>"
            for d in pending
        )
        intake_html = "".join(
            f'<div class="card"><b>{html.escape(it["id"])}</b> '
            f'<span class="badge">{html.escape(it["status"])}</span> '
            f'{html.escape(it["text"])}</div>'
            for it in intake
        ) or "<p>No intake items.</p>"

        ufb_html = "".join(
            f'<div class="card"><b>{html.escape(u["id"])}</b> '
            f'<span class="badge">{html.escape(u["status"])}</span> '
            f'{html.escape(u["title"])} '
            f'<code>{html.escape(u["test_ref"] or "unlinked")}</code></div>'
            for u in ufbs
        ) or "<p>No UFB items.</p>"

        council_cls = "pass" if council["ok"] else "fail"
        roles_html = "".join(
            f'<div class="card"><b>{html.escape(r["id"])}</b> '
            f'{"[VETO] " if r["veto"] else ""}{html.escape(r["title"])}</div>'
            for r in council["roles"]
        ) or "<p>No council roles registered.</p>"

        beta_cls = "pass" if beta["can_advance_next_phase"] else "warn"
        beta_rows = "".join(
            f'<div class="card"><b>{html.escape(br["id"])}</b> '
            f'<span class="badge">{html.escape(br["status"])}</span> '
            f'{html.escape(br["version"])} · fb={len(br["feedbacks"])} · refl={len(br["reflections"])}</div>'
            for br in beta["rounds"]
        ) or "<p>No Feishu beta rounds yet.</p>"

        token_input = (
            f'<input type="hidden" id="auth-token" value="{html.escape(self.auth_token)}">'
            if self.auth_token
            else ""
        )
        return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>superdev-antigravity console</title>
<style>{_STYLE}</style>
</head>
<body>
<h1>superdev-antigravity control console</h1>
<div class="banner">{len(pending)} decisions awaiting you</div>
<p>Project progress: {done}/{total} ({pct}%)</p>
<div class="bar"><div class="fill" style="width:{pct}%"></div></div>
<div class="kanban">{''.join(columns)}</div>
<div class="grid">
  <div class="panel">
    <h2>User Information Flow (Intake)</h2>
    {intake_html}
    <h2>UFB Zero-Regression Ledger</h2>
    {ufb_html}
  </div>
  <div class="panel">
    <h2>Permanent Review Council <span class="badge {council_cls}">{"PASS" if council["ok"] else "ACTION NEEDED"}</span></h2>
    <p>{html.escape(council["reason"])}</p>
    {roles_html}
    <h2>Feishu Beta &amp; Zero-Bother Evolution <span class="badge {beta_cls}">{"READY" if beta["can_advance_next_phase"] else "GATED"}</span></h2>
    <p>{html.escape(beta["gate_reason"])}</p>
    {beta_rows}
  </div>
</div>
<h2>Pending decisions</h2>
{token_input}
{decisions_html or "<p>No decisions waiting.</p>"}
</body>
</html>"""

    def _build_handler(self) -> type[BaseHTTPRequestHandler]:
        web = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:
                return

            def _authorized(self) -> bool:
                if web.auth_token is None:
                    return True
                candidates: list[str] = []
                auth = self.headers.get("Authorization") or ""
                if auth.startswith("Bearer "):
                    candidates.append(auth[len("Bearer "):].strip())
                query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
                candidates.extend(query.get("token", []))
                for token in candidates:
                    if token and hmac.compare_digest(token, web.auth_token):
                        return True
                self._send_json(401, {"ok": False, "error": "authentication failed: token missing or incorrect"})
                return False

            def do_GET(self) -> None:
                path = self.path.split("?", 1)[0]
                if path == "/healthz":
                    self._send_json(200, {"ok": True})
                    return
                if not self._authorized():
                    return
                if path == "/":
                    self._send(200, "text/html; charset=utf-8", web._render_home())
                elif path == "/decisions":
                    self._send_json(200, web._decisions_payload())
                elif path == "/tasks":
                    self._send_json(200, web._tasks_payload())
                elif path == "/api/intake":
                    self._send_json(200, web._intake_payload())
                elif path == "/api/council":
                    self._send_json(200, web._council_payload())
                elif path == "/api/beta":
                    self._send_json(200, web._beta_payload())
                elif path == "/api/principles":
                    self._send_json(200, web._principles_payload())
                elif path == "/api/state":
                    self._send_json(200, {
                        "tasks": web._tasks_payload(),
                        "decisions": web._decisions_payload(),
                        "intake": web._intake_payload(),
                        "ufb": web._ufb_payload(),
                        "council": web._council_payload(),
                        "beta": web._beta_payload(),
                        "principles": web._principles_payload(),
                    })
                else:
                    self._send_json(404, {"error": f"unknown path: {path}"})

            def do_POST(self) -> None:
                if not self._authorized():
                    return
                path = self.path.split("?", 1)[0]
                if path not in ("/decide", "/api/decide", "/api/intake", "/api/beta/feedback"):
                    self._send_json(404, {"error": f"unknown path: {path}"})
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    length = 0
                raw = self.rfile.read(length) if length > 0 else b""
                try:
                    body: Any = json.loads(raw.decode("utf-8")) if raw else {}
                except (ValueError, UnicodeDecodeError):
                    self._send_json(400, {"ok": False, "error": "request body is not valid JSON"})
                    return
                if not isinstance(body, dict):
                    self._send_json(400, {"ok": False, "error": "request body must be a JSON object"})
                    return

                if path == "/api/intake":
                    text = str(body.get("text") or "").strip()
                    source = str(body.get("source") or "web").strip()
                    if not text:
                        self._send_json(400, {"ok": False, "error": "missing text"})
                        return
                    item = IntakeLedger(web.superdev_dir / "intake.yml").capture(
                        text, source=source, event_log=web.event_log
                    )
                    self._send_json(200, {"ok": True, "item": item.to_dict()})
                    return

                if path == "/api/beta/feedback":
                    text = str(body.get("text") or "").strip()
                    round_id = body.get("round_id")
                    if not text:
                        self._send_json(400, {"ok": False, "error": "missing text"})
                        return
                    try:
                        updated, outcome = BetaLedger(web.superdev_dir).receive_reply(
                            web.repo_root,
                            text,
                            sender_id=str(body.get("sender_id") or "web"),
                            round_id=str(round_id) if round_id else None,
                            event_log=web.event_log,
                        )
                    except BetaError as exc:
                        self._send_json(400, {"ok": False, "error": str(exc)})
                        return
                    self._send_json(200, {"ok": True, "outcome": outcome, "round": updated.to_dict()})
                    return

                decision_id = body.get("decision_id")
                choice = body.get("choice")
                note = str(body.get("note") or "")
                if not decision_id or not choice:
                    self._send_json(400, {"ok": False, "error": "missing decision_id or choice"})
                    return
                try:
                    with web._db_lock:
                        result = web.projection.decide(str(decision_id), str(choice), note)
                except (LookupError, ValueError) as exc:
                    self._send_json(400, {"ok": False, "error": str(exc)})
                    return
                web.event_log.append(
                    EXPERT_DECIDED,
                    {"decision_id": result["decision_id"], "choice": result["action"], "note": note},
                )
                self._send_json(
                    200,
                    {"ok": True, "action": result["action"], "decision_id": result["decision_id"], "note": note},
                )

            def _send(self, status: int, ctype: str, body: str) -> None:
                data = body.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _send_json(self, status: int, payload: Any) -> None:
                self._send(status, "application/json; charset=utf-8", json.dumps(payload, ensure_ascii=False))

        return Handler

    def serve(self, port: int = DEFAULT_PORT, block: bool = False) -> ThreadingHTTPServer:
        server = _ReusableServer((HOST, port), self._build_handler())
        self._server = server
        if block:
            try:
                server.serve_forever()
            finally:
                server.server_close()
        else:
            threading.Thread(target=server.serve_forever, name="decision-web", daemon=True).start()
        return server
