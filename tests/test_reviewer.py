from superdev_agy.engines import EchoEngine
from superdev_agy.reviewer import Reviewer


def test_polyglot_deleted_test_files_and_line_cap():
    rev = Reviewer(engine=EchoEngine(["looks solid"]), max_added_lines=5)

    diff_del_js = "--- a/tests/e2e/lobby.spec.mjs\n+++ /dev/null\n@@ -1 +0,0 @@\n-test('x', () => {});\n"
    res = rev.review(diff_del_js)
    assert res.verdict == Reviewer.NEEDS_FIX
    assert rev.gate(res) is False
    assert any("deleted test file" in c for c in res.comments)

    diff_del_go = "--- a/pkg/foo_test.go\n+++ /dev/null\n-package foo\n"
    assert Reviewer().review(diff_del_go).verdict == Reviewer.NEEDS_FIX

    diff_big = "--- a/app.py\n+++ b/app.py\n" + "\n".join(f"+line_{i} = {i}" for i in range(7))
    res_big = Reviewer(max_added_lines=5).review(diff_big)
    assert res_big.verdict == Reviewer.NEEDS_FIX

    diff_ok = "--- a/app.py\n+++ b/app.py\n+# TODO: polish\n+x = 1\n"
    res_ok = Reviewer().review(diff_ok)
    assert res_ok.verdict == Reviewer.PASS
    assert any("TODO" in c for c in res_ok.comments)
