"""Tests for FakeExecutor's scripted response forms (incl. stderr)."""

from compoundops.executor.fake import FakeExecutor


class TestFakeExecutorScriptForms:
    def test_int_script_gives_empty_output(self):
        ex = FakeExecutor(script={"cmd": 1})
        result = ex.run("cmd")
        assert result.exit_code == 1
        assert result.stdout == "" and result.stderr == ""

    def test_two_tuple_sets_stdout(self):
        ex = FakeExecutor(script={"cmd": (0, "hello")})
        result = ex.run("cmd")
        assert result.ok and result.stdout == "hello" and result.stderr == ""

    def test_three_tuple_sets_stderr(self):
        ex = FakeExecutor(script={"cmd": (1, "", "Error: permission denied")})
        result = ex.run("cmd")
        assert result.exit_code == 1
        assert result.stderr == "Error: permission denied"

    def test_policy_can_return_three_tuple(self):
        ex = FakeExecutor(policy=lambda c: (1, "out", "err") if "boom" in c else 0)
        result = ex.run("boom")
        assert (result.stdout, result.stderr) == ("out", "err")
