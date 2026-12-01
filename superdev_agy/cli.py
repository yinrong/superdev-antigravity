"""Unified CLI (`superdev-agy`) covering setup, info-flow, council, UFB, rules, gates, and web console."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from superdev_agy import __version__
from superdev_agy.beta import (
    VALID_HUMAN_COSTS,
    VALID_UPGRADE_KINDS,
    BetaError,
    BetaLedger,
    render_delivery_brief_markdown,
)
from superdev_agy.check import check_project
from superdev_agy.clarify import Clarifier
from superdev_agy.council import CouncilRegistry, CouncilRole, RoleVerdict
from superdev_agy.events import EventLog
from superdev_agy.evidence import verify_evidence
from superdev_agy.feishu import FeishuError, OpenApiFeishuTransport, load_feishu_config
from superdev_agy.fingerprint import compute_tree_fingerprint
from superdev_agy.gate import GatePipeline
from superdev_agy.importspec import MAX_TASKS, SpecImportError, import_spec
from superdev_agy.installer import init_project, install_plugin
from superdev_agy.intake import IntakeError, IntakeLedger
from superdev_agy.ledger import LedgerError, load_plan, resolve_project_roots, set_mode
from superdev_agy.principles import PrinciplesError, PrinciplesRegistry
from superdev_agy.projection import Projection
from superdev_agy.rules import RulesRegistry
from superdev_agy.switch import get_switch_status, set_global_switch, set_project_switch
from superdev_agy.ufb import UfbError, UfbLedger
from superdev_agy.web import DEFAULT_PORT, DecisionWeb


def _project_paths(hint: str) -> tuple[Path, Path]:
    return resolve_project_roots(hint)


def cmd_init(args: argparse.Namespace) -> int:
    sd = init_project(
        args.dir,
        mode=args.mode,
        project_name=args.name,
        with_plugin=not args.no_plugin,
        pin_python=not args.portable_python,
    )
    print(f"Initialized superdev-antigravity in {sd} (mode={args.mode})")
    return 0


def cmd_install_plugin(args: argparse.Namespace) -> int:
    dest = install_plugin(
        target_dir=args.target,
        global_install=args.global_install,
        pin_python=not args.portable_python,
    )
    print(f"Installed Antigravity plugin to {dest}")
    return 0


def cmd_mode(args: argparse.Namespace) -> int:
    _, sd = _project_paths(args.project)
    plan_path = sd / "plan.yml"
    if not args.new_mode:
        plan = load_plan(plan_path)
        print(plan.mode)
        return 0
    plan = set_mode(plan_path, args.new_mode)
    print(f"Mode updated to {plan.mode}")
    return 0


def cmd_intake(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    ledger = IntakeLedger(sd / "intake.yml")
    log = EventLog(sd / "events.jsonl")
    if args.intake_cmd == "add":
        clarifier = Clarifier()
        text = args.text
        if clarifier.needs_clarification(text) and not args.allow_vague:
            q = clarifier.next_question(text)
            print(f"Clarification needed before capture: {q.text}")
            print("Options: " + " | ".join(q.options))
            if not args.answer:
                item = ledger.capture(text, source=args.source, event_log=log)
                print(f"Captured as {item.id} (status={item.status}); run clarify/classify next.")
                return 0
            text = clarifier.record_answer(text, q, args.answer)
            item = ledger.capture(text, source=args.source, event_log=log)
            ledger.record_clarification(item.id, q.text, args.answer, merged_text=text)
            print(f"Captured & clarified: {item.id}")
            return 0
        item = ledger.capture(text, source=args.source, event_log=log)
        print(f"Captured: {item.id} ({item.text})")
        return 0
    if args.intake_cmd == "list":
        items = ledger.unclassified() if args.pending else ledger.load()
        for it in items:
            print(f"{it.id}  [{it.status}]  kind={it.kind or '-'}  ref={it.embedded_ref or '-'}  {it.text}")
        return 0
    if args.intake_cmd == "classify":
        kwargs = json.loads(args.kwargs) if args.kwargs else {}
        try:
            item = ledger.classify_and_embed(args.item_id, args.kind, kwargs, repo_root, event_log=log)
        except IntakeError as e:
            print(f"Classify failed: {e}", file=sys.stderr)
            return 1
        print(f"Classified {item.id} -> {item.kind} ({item.embedded_ref})")
        return 0
    return 2


def cmd_clarify(args: argparse.Namespace) -> int:
    c = Clarifier()
    if not c.needs_clarification(args.text):
        print("Clear: no clarification needed.")
        return 0
    q = c.next_question(args.text)
    print(f"Q: {q.text}")
    print("Options: " + " | ".join(q.options))
    if args.answer:
        merged = c.record_answer(args.text, q, args.answer)
        print(f"Merged: {merged}")
    return 0


def cmd_council(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    reg = CouncilRegistry(sd)
    if args.council_cmd == "list":
        roles = reg.load_roles()
        if getattr(args, "json_out", False):
            print(json.dumps([r.to_dict() for r in roles], ensure_ascii=False))
            return 0
        for r in roles:
            print(f"{r.id}  required={r.required}  veto={r.veto}  tier={r.model_tier}  {r.title}")
        return 0
    if args.council_cmd == "export":
        plan = load_plan(sd / "plan.yml")
        roles = reg.load_roles()
        fp = compute_tree_fingerprint(repo_root)
        payload = {
            "project": plan.project,
            "mode": plan.mode,
            "fingerprint": fp,
            "roles": [r.to_dict() for r in roles],
        }
        print(json.dumps(payload, ensure_ascii=False))
        return 0
    if args.council_cmd == "add":
        role = CouncilRole(
            id=args.id,
            title=args.title,
            prompt=args.prompt,
            veto=args.veto,
            required=not args.optional,
            required_artifacts=args.artifact or [],
            model_tier=args.model_tier,
        )
        reg.add_role(role)
        print(f"Registered permanent council role: {role.id}")
        return 0
    if args.council_cmd == "status":
        st = reg.evaluate_freshness(repo_root)
        if getattr(args, "json_out", False):
            print(json.dumps({
                "ok": st.ok,
                "fingerprint": st.fingerprint,
                "missing_roles": st.missing_roles,
                "stale_roles": st.stale_roles,
                "failed_roles": st.failed_roles,
                "missing_artifacts": st.missing_artifacts,
                "reason": st.reason,
            }, ensure_ascii=False))
        else:
            print(f"ok={st.ok} fingerprint={st.fingerprint[:12]} reason={st.reason}")
        return 0 if st.ok else 1
    if args.council_cmd == "record":
        raw = json.loads(Path(args.verdicts_json).read_text(encoding="utf-8"))
        verdicts = [RoleVerdict.from_dict(v) for v in raw]
        fp = compute_tree_fingerprint(repo_root)
        run_payload = reg.record_verdicts(verdicts, fp, event_log=EventLog(sd / "events.jsonl"))
        st = reg.evaluate_freshness(repo_root)
        if getattr(args, "json_out", False):
            print(json.dumps({
                "ok": st.ok,
                "run_id": run_payload["run_id"],
                "fingerprint": fp,
                "reason": st.reason,
            }, ensure_ascii=False))
        else:
            print(f"Recorded {len(verdicts)} council verdict(s) for fingerprint {fp[:12]}")
        return 0
    return 2


def cmd_ufb(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    ledger = UfbLedger(sd / "ufb.yml")
    log = EventLog(sd / "events.jsonl")
    if args.ufb_cmd == "list":
        for u in ledger.load():
            print(f"{u.id}  [{u.status}]  test={u.test_ref or '-'}  {u.title}")
        return 0
    if args.ufb_cmd == "add":
        u = ledger.add(args.title, repro_steps=args.repro, source=args.source, event_log=log)
        print(f"Added {u.id}: {u.title}")
        return 0
    if args.ufb_cmd == "link":
        u = ledger.link_test(args.ufb_id, args.test_ref)
        print(f"Linked {u.id} -> {u.test_ref}")
        return 0
    if args.ufb_cmd == "verify":
        fp = compute_tree_fingerprint(repo_root)
        ok, msg = verify_evidence(repo_root)
        if not ok:
            print(f"Cannot verify UFB without fresh green gate: {msg}", file=sys.stderr)
            return 1
        try:
            u = ledger.mark_verified(args.ufb_id, repo_root, fp, event_log=log)
        except UfbError as e:
            print(f"UFB verify failed: {e}", file=sys.stderr)
            return 1
        print(f"Verified {u.id} at fingerprint {fp[:12]}")
        return 0
    return 2


def cmd_rule(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    reg = RulesRegistry(sd / "rules.yml")
    if args.rule_cmd == "list":
        for r in reg.load():
            print(f"{r.id}  [{r.severity}]  {r.title}: {r.description}")
        return 0
    if args.rule_cmd == "add":
        r = reg.add_rule(
            args.id, args.title, args.description, severity=args.severity, event_log=EventLog(sd / "events.jsonl")
        )
        reg.sync_to_agents_md(repo_root / "AGENTS.md")
        print(f"Added rule {r.id} and synced AGENTS.md")
        return 0
    if args.rule_cmd == "sync":
        out = reg.sync_to_agents_md(repo_root / "AGENTS.md")
        print(f"Synced rules to {out}")
        return 0
    return 2


def cmd_gate(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    if args.gate_cmd == "status":
        ok, msg = verify_evidence(repo_root)
        print(f"ok={ok} {msg}")
        return 0 if ok else 1
    if args.gate_cmd == "run":
        pipe = GatePipeline.from_config(repo_root)
        res, receipt = pipe.run_and_record(
            repo_root,
            evidence_paths=args.evidence or [],
            event_log=EventLog(sd / "events.jsonl"),
        )
        print(f"green={res.green} steps={receipt.steps_run} fingerprint={receipt.tree_fingerprint[:12]}")
        if not res.green and res.log_tail:
            print(res.log_tail)
        return 0 if res.green else 1
    return 2


def cmd_check(args: argparse.Namespace) -> int:
    target = Path(args.plan)
    if target.is_dir():
        problems = check_project(target)
    elif target.name == "plan.yml" and target.parent.name == ".superdev":
        problems = check_project(target.parent.parent)
    else:
        try:
            plan = load_plan(target)
        except LedgerError as e:
            print(f"Failed to load plan: {e}", file=sys.stderr)
            return 1
        from superdev_agy.check import check_plan
        problems = check_plan(plan, knowledge_dir=Path.cwd())
    if problems:
        print(f"validation found {len(problems)} issue(s):")
        for p in problems:
            print(f"- {p}")
        return 1
    print("validation passed: 0 issues")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _, sd = _project_paths(args.project)
    plan = load_plan(sd / "plan.yml")
    db_path = sd / "projection.db"
    rows: dict = {}
    if db_path.exists():
        with Projection(db_path) as proj:
            rows = {r["task_id"]: dict(r) for r in proj.conn.execute("SELECT * FROM tasks").fetchall()}
    if getattr(args, "json_out", False):
        done_statuses = {"done", "merged"}
        status_of = {t.id: t.status for t in plan.tasks}
        ready_tasks = [
            t.to_dict() for t in plan.tasks
            if t.status == "ready" and all(status_of.get(d) in done_statuses for d in t.depends_on)
        ]
        max_workers = sum(int(m.get("max_workers") or 0) for m in plan.modules) or 4
        from superdev_agy.research import KnowledgeBase
        kb = KnowledgeBase(sd / "kb.yml")
        print(json.dumps({
            "project": plan.project,
            "mode": plan.mode,
            "max_workers": max_workers,
            "ready_tasks": ready_tasks,
            "kb_medium": kb.inject("medium"),
        }, ensure_ascii=False))
        return 0
    print(f"project {plan.project} (mode={plan.mode}): {len(plan.tasks)} tasks")
    for t in plan.tasks:
        red = rows.get(t.id, {}).get("red_count", 0)
        print(f"{t.id}  {t.status}  red {red}")
    return 0


def cmd_round(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    with Projection(sd / "projection.db", status_path=sd / "status.yml") as proj:
        counts = proj.refresh_all(repo_root)
        log = EventLog(sd / "events.jsonl")
        proj.fire_pending(log, handlers={})
        pending = len(log.unfired())
    print(
        f"projection refreshed: tasks={counts['tasks']} intake={counts['intake']} "
        f"ufb={counts['ufb']} council_runs={counts['council_runs']}"
    )
    print(f"pending events: {pending}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    log = EventLog(args.log)
    ok, pos = log.verify()
    if ok:
        print(f"event log verification passed: {len(log)} events, hash chain intact")
        return 0
    print(f"event log verification failed: hash chain broken at event {pos}")
    return 1


def cmd_import_spec(args: argparse.Namespace) -> int:
    try:
        plan = import_spec(args.spec_dir, args.out_plan, max_tasks=args.max_tasks)
    except SpecImportError as e:
        print(f"spec import failed: {e}", file=sys.stderr)
        return 1
    print(f"import complete: {len(plan.tasks)} tasks written to {args.out_plan}")
    return 0


def cmd_web(args: argparse.Namespace) -> int:
    _, sd = _project_paths(args.project)
    proj = Projection(sd / "projection.db", status_path=sd / "status.yml")
    proj.refresh_all(sd)
    web = DecisionWeb(proj, EventLog(sd / "events.jsonl"), sd / "plan.yml", auth_token=args.token)
    print(f"Serving superdev-antigravity board on http://127.0.0.1:{args.port}/")
    try:
        web.serve(port=args.port, block=True)
    finally:
        proj.close()
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    issues = check_project(repo_root) if (sd / "plan.yml").is_file() else ["missing .superdev/plan.yml"]
    ok_log, pos = EventLog(sd / "events.jsonl").verify()
    if not ok_log:
        issues.append(f"events.jsonl hash chain broken at {pos}")
    plugin_dir = repo_root / ".agents" / "plugins" / "superdev-antigravity"
    has_plugin = (plugin_dir / "plugin.json").is_file() and (plugin_dir / "hooks.json").is_file()
    global_plugin_dir = Path.home() / ".gemini" / "config" / "plugins" / "superdev-antigravity"
    has_global_plugin = (global_plugin_dir / "plugin.json").is_file() and (global_plugin_dir / "hooks.json").is_file()
    sw = get_switch_status(repo_root)
    print(f"superdev-antigravity doctor (v{__version__})")
    print(f"- repo_root: {repo_root}")
    print(f"- local_plugin_installed: {has_plugin}")
    print(f"- global_plugin_installed: {has_global_plugin}")
    print(f"- switch_enabled: {sw['enabled']} ({sw['reason']})")
    print(f"- event_log_intact: {ok_log}")
    print(f"- contract_issues: {len(issues)}")
    for it in issues:
        print(f"  * {it}")
    return 0 if not issues else 1


def cmd_switch(args: argparse.Namespace) -> int:
    repo_root = Path(args.project).resolve()
    action = args.switch_cmd
    if action == "status":
        st = get_switch_status(repo_root)
        if getattr(args, "json_out", False):
            print(json.dumps(st, ensure_ascii=False))
        else:
            print(f"enabled={st['enabled']} ({st['reason']})")
            print(f"project_override={st['project_override']}")
            print(f"global_default={st['global_default']}")
            print(f"global_config={st['global_config_path']}")
        return 0

    if getattr(args, "global_scope", False):
        if action == "auto":
            print("Switch error: --global does not accept 'auto'; use 'on' or 'off'", file=sys.stderr)
            return 1
        cfg_path = set_global_switch(action == "on")
        print(f"Global switch set to {action} ({cfg_path})")
        return 0

    sentinel = set_project_switch(repo_root, action)
    if sentinel is None:
        print(f"Project switch set to auto ({repo_root})")
    else:
        print(f"Project switch set to {action} ({sentinel})")
    return 0


def cmd_principle(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    reg = PrinciplesRegistry(sd / "principles.yml")
    log = EventLog(sd / "events.jsonl")
    if args.principle_cmd == "list":
        fps = reg.load()
        if getattr(args, "json_out", False):
            print(json.dumps([p.to_dict() for p in fps], ensure_ascii=False))
            return 0
        for p in fps:
            print(f"{p.id} (rev.{p.revision})  {p.title}  [{p.check_ref}]  {p.axiom}")
        return 0
    if args.principle_cmd == "upsert":
        try:
            fp, action = reg.upsert_principle(
                repo_root,
                title=args.title,
                axiom=args.axiom,
                auto_check=args.auto_check,
                check_ref=args.check_ref,
                principle_id=args.principle_id,
                round_id=args.round_id,
                reason=args.reason,
                event_log=log,
            )
        except PrinciplesError as e:
            print(f"Principle upsert failed: {e}", file=sys.stderr)
            return 1
        reg.sync_to_agents_md(repo_root / "AGENTS.md")
        print(f"{action.capitalize()} {fp.id} (rev.{fp.revision}) -> {fp.check_ref} (synced AGENTS.md)")
        return 0
    if args.principle_cmd == "sync":
        out = reg.sync_to_agents_md(repo_root / "AGENTS.md")
        print(f"Synced first principles to {out}")
        return 0
    return 2


def cmd_beta(args: argparse.Namespace) -> int:
    repo_root, sd = _project_paths(args.project)
    ledger = BetaLedger(sd)
    log = EventLog(sd / "events.jsonl")

    if args.beta_cmd == "status":
        rounds = ledger.load()
        latest = rounds[-1] if rounds else None
        can_adv, adv_reason = ledger.can_advance_next_phase()
        if getattr(args, "json_out", False):
            print(json.dumps({
                "can_advance_next_phase": can_adv,
                "gate_reason": adv_reason,
                "latest": latest.to_dict() if latest else None,
                "rounds": [r.to_dict() for r in rounds],
            }, ensure_ascii=False))
            return 0
        if latest is None:
            print("No beta rounds yet (can_advance_next_phase=True)")
            return 0
        print(
            f"{latest.id}  iter={latest.iteration}  ver={latest.version}  "
            f"status={latest.status}  fb={len(latest.feedbacks)}  refl={len(latest.reflections)}  "
            f"can_advance={can_adv}"
        )
        return 0

    if args.beta_cmd == "diag":
        try:
            cfg = load_feishu_config(args.feishu_config)
            info = OpenApiFeishuTransport(cfg).diagnose()
        except FeishuError as e:
            print(f"Feishu diag failed: {e}", file=sys.stderr)
            return 1
        print(json.dumps(info, ensure_ascii=False))
        return 0

    if args.beta_cmd == "send":
        transport = None
        if not args.dry_run:
            try:
                cfg = load_feishu_config(args.feishu_config)
                transport = OpenApiFeishuTransport(cfg)
            except FeishuError as e:
                print(f"Feishu config failed: {e}", file=sys.stderr)
                return 1
        try:
            rnd, msg = ledger.send_beta(
                repo_root,
                iteration=args.iteration,
                version=args.version,
                summary=args.summary,
                preview_url=args.preview_url,
                transport=transport,
                dry_run=args.dry_run,
                to=args.to,
                id_type=args.id_type,
                changes=args.change or None,
                auto_checks_run=args.auto_check_run or None,
                revised_principle_ids=args.principle_id or None,
                event_log=log,
            )
        except (BetaError, FeishuError) as e:
            print(f"Beta send failed: {e}", file=sys.stderr)
            return 1
        print(f"Sent {rnd.id} ({rnd.version}) status={rnd.status} brief={rnd.brief_path}\n{msg}\n")
        print(render_delivery_brief_markdown(rnd))
        return 0

    if args.beta_cmd == "poll":
        try:
            cfg = load_feishu_config(args.feishu_config)
            transport = OpenApiFeishuTransport(cfg)
            rnd, outcome = ledger.poll_feishu(repo_root, transport, round_id=args.round_id, event_log=log)
        except (BetaError, FeishuError) as e:
            print(f"Beta poll failed: {e}", file=sys.stderr)
            return 1
        print(f"round={rnd.id} status={rnd.status} outcome={outcome or 'no_new_reply'}")
        return 0

    if args.beta_cmd == "history":
        try:
            cfg = load_feishu_config(args.feishu_config)
            msgs = OpenApiFeishuTransport(cfg).fetch_history(
                chat_id=args.chat_id or "",
                limit=args.limit,
            )
        except FeishuError as e:
            print(f"Feishu history failed: {e}", file=sys.stderr)
            return 1
        payload = [
            {
                "message_id": m.message_id,
                "chat_id": m.chat_id,
                "sender_id": m.sender_id,
                "sender_type": m.sender_type,
                "msg_type": m.msg_type,
                "text": m.text,
                "image_key": m.image_key,
                "create_time_ms": m.create_time_ms,
            }
            for m in msgs
        ]
        print(json.dumps({"count": len(payload), "messages": payload}, ensure_ascii=False, indent=2))
        return 0

    if args.beta_cmd == "fetch-media":
        try:
            cfg = load_feishu_config(args.feishu_config)
            dest = OpenApiFeishuTransport(cfg).download_resource(
                args.message_id,
                args.file_key,
                args.output,
                resource_type=args.resource_type,
            )
        except FeishuError as e:
            print(f"Feishu fetch-media failed: {e}", file=sys.stderr)
            return 1
        print(json.dumps({"ok": True, "path": str(dest), "bytes": dest.stat().st_size}, ensure_ascii=False))
        return 0

    if args.beta_cmd == "receive":
        try:
            rnd, outcome = ledger.receive_reply(
                repo_root,
                args.text,
                sender_id=args.sender,
                round_id=args.round_id,
                auto_ufb=not args.no_auto_ufb,
                event_log=log,
            )
        except BetaError as e:
            print(f"Beta receive failed: {e}", file=sys.stderr)
            return 1
        print(f"round={rnd.id} status={rnd.status} outcome={outcome}")
        return 0

    if args.beta_cmd == "reflect":
        try:
            refl = ledger.record_reflection(
                repo_root,
                round_id=args.round_id,
                feedback_id=args.feedback_id,
                human_cost=args.human_cost,
                why_missed=args.why_missed,
                upgrade_kind=args.upgrade_kind,
                upgrade_ref=args.upgrade_ref,
                justification=args.justification,
                methodology_note=args.methodology_note,
                principle_id=args.principle_id,
                principle_title=args.principle_title,
                principle_axiom=args.principle_axiom,
                auto_check=args.auto_check,
                principle_action=args.principle_action,
                event_log=log,
            )
        except BetaError as e:
            print(f"Beta reflect failed: {e}", file=sys.stderr)
            return 1
        extra = f" principle={refl.first_principle_id}({refl.first_principle_action})" if refl.first_principle_id else ""
        print(
            f"Recorded reflection for {refl.feedback_id}: kind={refl.upgrade_kind} "
            f"ref={refl.upgrade_ref or refl.justification}{extra}"
        )
        return 0

    if args.beta_cmd == "ai-caught":
        try:
            issue = ledger.record_ai_caught(
                repo_root,
                title=args.title,
                caught_by=args.caught_by,
                fix_summary=args.fix_summary,
                fix_ref=args.fix_ref,
                principle_id=args.principle_id,
                event_log=log,
            )
        except BetaError as e:
            print(f"Beta ai-caught failed: {e}", file=sys.stderr)
            return 1
        print(f"Recorded {issue.id}: {issue.title} (caught_by={issue.caught_by})")
        return 0

    if args.beta_cmd == "brief":
        try:
            print(ledger.render_delivery_brief(args.round_id))
        except BetaError as e:
            print(f"Beta brief failed: {e}", file=sys.stderr)
            return 1
        return 0

    if args.beta_cmd == "approve":
        try:
            rnd, _ = ledger.receive_reply(
                repo_root,
                args.text,
                round_id=args.round_id,
                event_log=log,
            )
        except BetaError as e:
            print(f"Beta approve failed: {e}", file=sys.stderr)
            return 1
        print(f"round={rnd.id} status={rnd.status}")
        return 0

    if args.beta_cmd == "can-advance":
        ok, reason = ledger.can_advance_next_phase()
        print(f"can_advance={ok} ({reason})")
        return 0 if ok else 1

    return 2


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="superdev-agy", description="Antigravity-native superdev CLI")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", metavar="<command>")

    sp = sub.add_parser("init", help="Initialize .superdev/ and optional native plugin")
    sp.add_argument("dir", nargs="?", default=".", help="Target repository directory")
    sp.add_argument("--mode", choices=("explore", "strict"), default="strict")
    sp.add_argument("--name", default=None)
    sp.add_argument("--no-plugin", action="store_true")
    sp.add_argument("--portable-python", action="store_true")
    sp.set_defaults(func=cmd_init)

    sp = sub.add_parser("install-plugin", help="Install native Antigravity plugin")
    sp.add_argument("--target", default=".", help="Workspace root directory")
    sp.add_argument("--global", dest="global_install", action="store_true")
    sp.add_argument("--portable-python", action="store_true")
    sp.set_defaults(func=cmd_install_plugin)

    sp = sub.add_parser("mode", help="Get or set operating mode (explore/strict)")
    sp.add_argument("new_mode", nargs="?", choices=("explore", "strict"))
    sp.add_argument("--project", default=".")
    sp.set_defaults(func=cmd_mode)

    sp = sub.add_parser("intake", help="Manage user information flow ledger")
    sp.add_argument("--project", default=".")
    isub = sp.add_subparsers(dest="intake_cmd", required=True)
    ia = isub.add_parser("add")
    ia.add_argument("text")
    ia.add_argument("--source", default="user")
    ia.add_argument("--answer", default=None)
    ia.add_argument("--allow-vague", action="store_true")
    il = isub.add_parser("list")
    il.add_argument("--pending", action="store_true")
    ic = isub.add_parser("classify")
    ic.add_argument("item_id")
    ic.add_argument("kind", choices=("task", "council_role", "rule", "ufb", "spec_change"))
    ic.add_argument("--kwargs", default="{}")
    sp.set_defaults(func=cmd_intake)

    sp = sub.add_parser("clarify", help="Detect vague words and propose 1 question")
    sp.add_argument("text")
    sp.add_argument("--answer", default=None)
    sp.set_defaults(func=cmd_clarify)

    sp = sub.add_parser("council", help="Manage permanent Review Council")
    sp.add_argument("--project", default=".")
    csub = sp.add_subparsers(dest="council_cmd", required=True)
    cl = csub.add_parser("list")
    cl.add_argument("--json", dest="json_out", action="store_true")
    csub.add_parser("export")
    ca = csub.add_parser("add")
    ca.add_argument("--id", required=True)
    ca.add_argument("--title", required=True)
    ca.add_argument("--prompt", required=True)
    ca.add_argument("--veto", action="store_true")
    ca.add_argument("--optional", action="store_true")
    ca.add_argument("--artifact", action="append")
    ca.add_argument("--model-tier", default="inherit")
    cs = csub.add_parser("status")
    cs.add_argument("--json", dest="json_out", action="store_true")
    cr = csub.add_parser("record")
    cr.add_argument("verdicts_json")
    cr.add_argument("--json", dest="json_out", action="store_true")
    sp.set_defaults(func=cmd_council)

    sp = sub.add_parser("ufb", help="Manage User Feedback Bug zero-regression ledger")
    sp.add_argument("--project", default=".")
    usub = sp.add_subparsers(dest="ufb_cmd", required=True)
    usub.add_parser("list")
    ua = usub.add_parser("add")
    ua.add_argument("title")
    ua.add_argument("--repro", default="")
    ua.add_argument("--source", default="user")
    ul = usub.add_parser("link")
    ul.add_argument("ufb_id")
    ul.add_argument("test_ref")
    uv = usub.add_parser("verify")
    uv.add_argument("ufb_id")
    sp.set_defaults(func=cmd_ufb)

    sp = sub.add_parser("rule", help="Manage permanent rules synced to AGENTS.md")
    sp.add_argument("--project", default=".")
    rsub = sp.add_subparsers(dest="rule_cmd", required=True)
    rsub.add_parser("list")
    ra = rsub.add_parser("add")
    ra.add_argument("--id", required=True)
    ra.add_argument("--title", required=True)
    ra.add_argument("--description", required=True)
    ra.add_argument("--severity", choices=("must", "should"), default="must")
    rsub.add_parser("sync")
    sp.set_defaults(func=cmd_rule)

    sp = sub.add_parser("gate", help="Run or inspect quality gate & receipt")
    sp.add_argument("--project", default=".")
    gsub = sp.add_subparsers(dest="gate_cmd", required=True)
    gr = gsub.add_parser("run")
    gr.add_argument("--evidence", action="append")
    gsub.add_parser("status")
    sp.set_defaults(func=cmd_gate)

    sp = sub.add_parser("check", help="Validate plan.yml or full .superdev project")
    sp.add_argument("plan")
    sp.set_defaults(func=cmd_check)

    sp = sub.add_parser("status", help="Show task status and red counts")
    sp.add_argument("project", nargs="?", default=".")
    sp.add_argument("--json", dest="json_out", action="store_true")
    sp.set_defaults(func=cmd_status)

    sp = sub.add_parser("round", help="Refresh SQLite projection and list pending events")
    sp.add_argument("project", nargs="?", default=".")
    sp.set_defaults(func=cmd_round)

    sp = sub.add_parser("verify", help="Verify EventLog SHA-256 hash chain")
    sp.add_argument("log")
    sp.set_defaults(func=cmd_verify)

    sp = sub.add_parser("import-spec", help="Import spec-kit checklist into plan.yml")
    sp.add_argument("spec_dir")
    sp.add_argument("out_plan")
    sp.add_argument("--max-tasks", type=int, default=MAX_TASKS)
    sp.set_defaults(func=cmd_import_spec)

    sp = sub.add_parser("web", help="Start local web control board")
    sp.add_argument("project", nargs="?", default=".")
    sp.add_argument("--port", type=int, default=DEFAULT_PORT)
    sp.add_argument("--token", default=None)
    sp.set_defaults(func=cmd_web)

    sp = sub.add_parser("doctor", help="Audit repository health and plugin state")
    sp.add_argument("project", nargs="?", default=".")
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("switch", help="Control global/project superdev-antigravity trigger switch")
    sw_sub = sp.add_subparsers(dest="switch_cmd", required=True)
    for act in ("on", "off", "auto"):
        act_p = sw_sub.add_parser(act)
        act_p.add_argument("--project", default=".")
        act_p.add_argument("--global", dest="global_scope", action="store_true")
    sw_st = sw_sub.add_parser("status")
    sw_st.add_argument("--project", default=".")
    sw_st.add_argument("--json", dest="json_out", action="store_true")
    sp.set_defaults(func=cmd_switch)

    sp = sub.add_parser("principle", help="Manage first-principles auto-check invariants")
    sp.add_argument("--project", default=".")
    psub = sp.add_subparsers(dest="principle_cmd", required=True)
    pl = psub.add_parser("list")
    pl.add_argument("--json", dest="json_out", action="store_true")
    pu = psub.add_parser("upsert")
    pu.add_argument("--id", dest="principle_id", default="")
    pu.add_argument("--title", required=True)
    pu.add_argument("--axiom", required=True)
    pu.add_argument("--auto-check", required=True)
    pu.add_argument("--check-ref", required=True)
    pu.add_argument("--round-id", default="")
    pu.add_argument("--reason", default="")
    psub.add_parser("sync")
    sp.set_defaults(func=cmd_principle)

    sp = sub.add_parser("beta", help="Manage Feishu beta delivery & zero-bother self-evolution loop")
    sp.add_argument("--project", default=".")
    bsub = sp.add_subparsers(dest="beta_cmd", required=True)
    bs = bsub.add_parser("status")
    bs.add_argument("--json", dest="json_out", action="store_true")
    bd = bsub.add_parser("diag")
    bd.add_argument("--feishu-config", default=None)
    bsend = bsub.add_parser("send")
    bsend.add_argument("--iteration", required=True)
    bsend.add_argument("--version", required=True)
    bsend.add_argument("--summary", required=True)
    bsend.add_argument("--preview-url", default="")
    bsend.add_argument("--dry-run", action="store_true")
    bsend.add_argument("--to", default=None)
    bsend.add_argument("--id-type", default=None)
    bsend.add_argument("--feishu-config", default=None)
    bsend.add_argument("--change", action="append", help="Concrete change item (repeatable)")
    bsend.add_argument("--auto-check-run", action="append", help="Automated check executed (repeatable)")
    bsend.add_argument("--principle-id", action="append", help="Revised first-principle ID (repeatable)")
    bp = bsub.add_parser("poll")
    bp.add_argument("--round-id", default=None)
    bp.add_argument("--feishu-config", default=None)
    bhist = bsub.add_parser("history", help="Read recent Feishu messages including post/image keys")
    bhist.add_argument("--chat-id", default="")
    bhist.add_argument("--limit", type=int, default=10)
    bhist.add_argument("--feishu-config", default=None)
    bmedia = bsub.add_parser("fetch-media", help="Download a Feishu image/file attachment via FEISHU_* env vars")
    bmedia.add_argument("message_id")
    bmedia.add_argument("file_key")
    bmedia.add_argument("output")
    bmedia.add_argument("--type", dest="resource_type", choices=["image", "file"], default="image")
    bmedia.add_argument("--feishu-config", default=None)
    brec = bsub.add_parser("receive")
    brec.add_argument("text")
    brec.add_argument("--round-id", default=None)
    brec.add_argument("--sender", default="user")
    brec.add_argument("--no-auto-ufb", action="store_true")
    bref = bsub.add_parser("reflect")
    bref.add_argument("--round-id", default=None)
    bref.add_argument("--feedback-id", default="")
    bref.add_argument("--human-cost", choices=VALID_HUMAN_COSTS, required=True)
    bref.add_argument("--why-missed", required=True)
    bref.add_argument("--upgrade-kind", choices=VALID_UPGRADE_KINDS, required=True)
    bref.add_argument("--upgrade-ref", default="")
    bref.add_argument("--justification", default="")
    bref.add_argument("--methodology-note", default="")
    bref.add_argument("--principle-id", default="")
    bref.add_argument("--principle-title", default="")
    bref.add_argument("--principle-axiom", default="")
    bref.add_argument("--auto-check", default="")
    bref.add_argument("--principle-action", default="")
    bai = bsub.add_parser("ai-caught")
    bai.add_argument("--title", required=True)
    bai.add_argument("--caught-by", required=True)
    bai.add_argument("--fix-summary", required=True)
    bai.add_argument("--fix-ref", default="")
    bai.add_argument("--principle-id", default="")
    bbrief = bsub.add_parser("brief")
    bbrief.add_argument("--round-id", default=None)
    bapp = bsub.add_parser("approve")
    bapp.add_argument("--round-id", default=None)
    bapp.add_argument("--text", default="通过")
    bsub.add_parser("can-advance")
    sp.set_defaults(func=cmd_beta)

    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    if not hasattr(args, "func"):
        parser.print_help(sys.stderr)
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
