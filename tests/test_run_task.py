"""Tests for the generic run-task workflow (tasks: manifest entries)."""

from pathlib import Path

import yaml

from compoundops.executor.fake import FakeExecutor
from compoundops.models.run import RunStatus
from compoundops.safety.policy import SafetyMode
from compoundops.workflow.run_task import run as run_run_task

from test_workflows import make_ctx

TASKS_MANIFEST = """\
project: {name: v4}
environments:
  dev: {type: local}
  prod: {type: local}
services:
  api:
    type: process
    health: {type: command, command: 'true'}
tasks:
  build:
    command: sh scripts/build.sh
    timeout: 120
    verify: health
  plain:
    command: sh scripts/plain.sh
"""


def make_tasks_ctx(tmp_path, task, mode, executor=None, env_name="dev", **options):
    ops = tmp_path / ".ops"
    ops.mkdir(exist_ok=True)
    (ops / "project-ops.yaml").write_text(TASKS_MANIFEST)
    return make_ctx(tmp_path, task, mode, executor=executor, env_name=env_name,
                    **options)


class TestRunTaskWorkflow:
    def test_read_mode_blocked(self, tmp_path):
        ex = FakeExecutor()
        ctx = make_tasks_ctx(tmp_path, "build", SafetyMode.read, executor=ex)
        result = run_run_task(ctx)
        assert result.status is RunStatus.blocked and ex.calls == []

    def test_apply_executes_with_evidence_and_verify(self, tmp_path):
        ex = FakeExecutor(script={"sh scripts/build.sh": (0, "built 33790 items")})
        ctx = make_tasks_ctx(tmp_path, "build", SafetyMode.apply, executor=ex)
        result = run_run_task(ctx)
        assert result.status is RunStatus.successful
        ev = ctx.recorder.run_dir / "evidence" / "build-output.txt"
        assert "33790" in ev.read_text()
        data = yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert data["task"] == "build"
        assert (ctx.recorder.run_dir / "evidence" / "post-task-health.json").exists()

    def test_apply_failure_captures_output(self, tmp_path):
        ex = FakeExecutor(script={"sh scripts/build.sh": (1, "", "Error: index write failed")})
        ctx = make_tasks_ctx(tmp_path, "build", SafetyMode.apply, executor=ex)
        result = run_run_task(ctx)
        assert result.status is RunStatus.failed
        assert "index write failed" in (ctx.recorder.run_dir / "evidence"
                                        / "build-output.txt").read_text()

    def test_verify_failure_fails_the_run(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        (ops / "project-ops.yaml").write_text(TASKS_MANIFEST.replace(
            "command: 'true'", "command: 'false'"))
        ex = FakeExecutor(script={"sh scripts/build.sh": (0, "ok"),
                                  "false": 1})
        ctx = make_ctx(tmp_path, "build", SafetyMode.apply, executor=ex)
        result = run_run_task(ctx)
        assert result.status is RunStatus.failed

    def test_no_verify_flag_skips_health(self, tmp_path):
        ex = FakeExecutor(script={"sh scripts/plain.sh": (0, "done")})
        ctx = make_tasks_ctx(tmp_path, "plain", SafetyMode.apply, executor=ex)
        result = run_run_task(ctx)
        assert result.status is RunStatus.successful
        assert not (ctx.recorder.run_dir / "evidence"
                    / "post-task-health.json").exists()

    def test_protected_env_requires_approve(self, tmp_path):
        ex = FakeExecutor()
        ctx = make_tasks_ctx(tmp_path, "build", SafetyMode.apply, executor=ex,
                             env_name="prod", approve=False)
        result = run_run_task(ctx)
        assert result.status is RunStatus.blocked
        assert "--approve" in result.human_text()
        assert not any("build.sh" in c.command for c in ex.calls)
