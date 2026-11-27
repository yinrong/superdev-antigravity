from superdev_agy.council import CouncilRegistry, CouncilRole, RoleVerdict
from superdev_agy.events import EventLog
from superdev_agy.fingerprint import compute_tree_fingerprint


def test_council_freshness_veto_and_stale_invalidation(tmp_path):
    sd = tmp_path / ".superdev"
    sd.mkdir()
    (tmp_path / "src.py").write_text("v = 1\n", encoding="utf-8")
    (tmp_path / "shot.png").write_bytes(b"png")

    reg = CouncilRegistry(sd)
    reg.add_role(
        CouncilRole(
            id="art-director",
            title="Art Director",
            prompt="Check shot.png",
            veto=True,
            required=True,
            required_artifacts=["shot.png"],
        )
    )
    reg.add_role(
        CouncilRole(id="ux-critic", title="UX Critic", prompt="Check UX", required=True)
    )

    st0 = reg.evaluate_freshness(tmp_path)
    assert not st0.ok
    assert set(st0.missing_roles) == {"art-director", "ux-critic"}

    fp1 = compute_tree_fingerprint(tmp_path)
    log = EventLog(sd / "events.jsonl")
    reg.record_verdicts(
        [
            RoleVerdict(role_id="art-director", verdict="PASS", summary="ok", evidence=["shot.png"]),
            RoleVerdict(role_id="ux-critic", verdict="FAIL", summary="bad", blocking_issues=["overlap"]),
        ],
        fp1,
        event_log=log,
    )
    st1 = reg.evaluate_freshness(tmp_path)
    assert not st1.ok
    assert st1.failed_roles == ["ux-critic"]

    # Both pass -> fresh ok
    reg.record_verdicts(
        [
            RoleVerdict(role_id="art-director", verdict="PASS", summary="ok"),
            RoleVerdict(role_id="ux-critic", verdict="PASS", summary="ok"),
        ],
        fp1,
        event_log=log,
    )
    assert reg.evaluate_freshness(tmp_path).ok

    # Any source edit MUST invalidate stale PASS verdicts
    (tmp_path / "src.py").write_text("v = 2\n", encoding="utf-8")
    st2 = reg.evaluate_freshness(tmp_path)
    assert not st2.ok
    assert set(st2.stale_roles) == {"art-director", "ux-critic"}
