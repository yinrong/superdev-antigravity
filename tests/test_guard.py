from superdev_agy.guard import ACTION_TERMINATE, _parse_ps, enforce, overload, parse_tasklist


def test_guard_parsing_enforce_and_overload():
    csv_out = '"python.exe","1234","Console","1","150,324 K"\n"big.exe","9999","Console","1","9,000,000 K"\n'
    procs = parse_tasklist(csv_out)
    assert len(procs) == 2
    assert procs[0]["pid"] == 1234

    actions = enforce(procs, mem_limit_mb=8192)
    assert len(actions) == 1
    assert actions[0]["pid"] == 9999
    assert actions[0]["action"] == ACTION_TERMINATE

    ps_procs = _parse_ps("42 python3 204800\n")
    assert ps_procs[0]["memory_mb"] == 200.0
    assert overload([{"memory_mb": 950}], total_mem_mb=1000) is True
    assert overload([{"memory_mb": 800}], total_mem_mb=1000) is False
