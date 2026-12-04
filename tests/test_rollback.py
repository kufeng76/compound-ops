"""Tests for the rollback workflow (plan-first, approval-gated)."""

from compoundops.executor.fake import FakeExecutor
from compoundops.models.run import RunStatus
from compoundops.safety.policy import SafetyMode
from compoundops.workflow.rollback import run as run_rollback

from test_workflows import make_ctx


class TestRollbackWorkflow:
    def test_read_mode_blocked(self, tmp_project):
        ex = FakeExecutor()
        ctx = make_ctx(tmp_project, "rollback", SafetyMode.read, executor=ex)
        result = run_rollback(ctx)
        assert result.status is RunStatus.blocked
        assert result.exit_code == 2
        assert ex.calls == []

    def test_plan_mode_shows_command_without_executing(self, tmp_project):
        ex = FakeExecutor()
        ctx = make_ctx(tmp_project, "rollback", SafetyMode.plan, executor=ex)
        result = run_rollback(ctx)
        assert result.exit_code == 0
        assert "rollback.sh" in result.human_text()
        assert result.payload["rollback"]["executed"] is False
        assert not any("rollback.sh" in c.command for c in ex.calls)

    def test_apply_executes_and_records_evidence(self, tmp_project):
        ex = FakeExecutor(script={"./scripts/rollback.sh": (0, "rolled back")})
        ctx = make_ctx(tmp_project, "rollback", SafetyMode.apply, executor=ex)
        result = run_rollback(ctx)
        assert result.status is RunStatus.successful
        assert any("rollback.sh" in c.command for c in ex.calls)
        assert "rolled back" in (ctx.recorder.run_dir / "evidence"
                                 / "rollback-output.txt").read_text()

    def test_apply_failure_captures_stderr_evidence(self, tmp_project):
        ex = FakeExecutor(script={"./scripts/rollback.sh": (1, "", "docker: no such container")})
        ctx = make_ctx(tmp_project, "rollback", SafetyMode.apply, executor=ex)
        result = run_rollback(ctx)
        assert result.status is RunStatus.failed
        assert result.exit_code == 1
        assert "docker: no such container" in (ctx.recorder.run_dir / "evidence"
                                               / "rollback-output.txt").read_text()

    def test_protected_env_requires_approve(self, tmp_project):
        ex = FakeExecutor()
        ctx = make_ctx(tmp_project, "rollback", SafetyMode.apply, executor=ex,
                       env_name="prod", approve=False)
        result = run_rollback(ctx)
        assert result.status is RunStatus.blocked
        assert "--approve" in result.human_text()
        assert not any("rollback.sh" in c.command for c in ex.calls)

    def test_no_rollback_command_is_config_error(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        (ops / "project-ops.yaml").write_text(
            "project: {name: x}\nenvironments: {dev: {type: local}}\n")
        ctx = make_ctx(tmp_path, "rollback", SafetyMode.plan)
        result = run_rollback(ctx)
        assert result.exit_code == 3
        assert "no rollback command" in result.human_text()
