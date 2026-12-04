"""Tests for executor result shape, LocalExecutor, and FakeExecutor."""

import time

import pytest

from compoundops.executor.fake import FakeExecutor
from compoundops.executor.local import LocalExecutor
from compoundops.models.execution import CommandResult, ExecStatus


class TestCommandResult:
    def test_to_dict_is_json_serializable(self):
        r = CommandResult(
            command="echo hi",
            argv=["sh", "-c", "echo hi"],
            host="local",
            status=ExecStatus.successful,
            exit_code=0,
            stdout="hi\n",
            stderr="",
            started_at="2026-09-19T00:00:00",
            finished_at="2026-09-19T00:00:01",
            duration_s=1.0,
        )
        import json

        d = json.loads(json.dumps(r.to_dict()))
        assert d["status"] == "successful"
        assert d["exit_code"] == 0


class TestLocalExecutor:
    def test_success(self):
        ex = LocalExecutor()
        r = ex.run("echo hello")
        assert r.status is ExecStatus.successful
        assert r.exit_code == 0
        assert "hello" in r.stdout
        assert r.host == "local"
        assert r.duration_s >= 0

    def test_failure_captures_exit_code_and_stderr(self):
        ex = LocalExecutor()
        r = ex.run("echo oops >&2; exit 3")
        assert r.status is ExecStatus.failed
        assert r.exit_code == 3
        assert "oops" in r.stderr

    def test_timeout(self):
        ex = LocalExecutor()
        start = time.monotonic()
        r = ex.run("sleep 5", timeout=1)
        elapsed = time.monotonic() - start
        assert r.status is ExecStatus.timeout
        assert r.exit_code is None
        assert elapsed < 4  # killed at ~1s, not 5s

    def test_cwd_and_env(self, tmp_path):
        ex = LocalExecutor()
        r = ex.run("pwd; echo $OPS_TEST_VAR", cwd=str(tmp_path), env={"OPS_TEST_VAR": "injected"})
        assert r.status is ExecStatus.successful
        assert str(tmp_path) in r.stdout
        assert "injected" in r.stdout

    def test_argv_recorded_for_shell_run(self):
        ex = LocalExecutor()
        r = ex.run("true")
        assert r.argv == ["sh", "-c", "true"]

    def test_missing_program_is_error_not_crash(self):
        ex = LocalExecutor()
        r = ex.run("definitely-not-a-real-program-xyz --version")
        # sh reports "command not found" with exit 127 -> failed, not an exception
        assert r.status is ExecStatus.failed
        assert r.exit_code == 127


class TestLocalBaseEnv:
    def test_base_env_reaches_the_command(self):
        ex = LocalExecutor(base_env={"V4_TEST_VAR": "hello-v4"})
        result = ex.run("echo $V4_TEST_VAR")
        assert result.ok
        assert result.stdout.strip() == "hello-v4"

    def test_call_env_overrides_base_env(self):
        ex = LocalExecutor(base_env={"V4_TEST_VAR": "base"})
        result = ex.run("echo $V4_TEST_VAR", env={"V4_TEST_VAR": "call"})
        assert result.stdout.strip() == "call"


class TestFakeExecutor:
    def test_records_calls_in_order(self):
        ex = FakeExecutor()
        ex.run("first")
        ex.run("second")
        assert [c.command for c in ex.calls] == ["first", "second"]

    def test_scripted_exit_code(self):
        ex = FakeExecutor(script={"boom": 7})
        ok = ex.run("fine")
        bad = ex.run("boom")
        assert ok.status is ExecStatus.successful
        assert bad.status is ExecStatus.failed
        assert bad.exit_code == 7

    def test_scripted_stdout(self):
        ex = FakeExecutor(script={"cat file": (0, "contents\n")})
        r = ex.run("cat file")
        assert r.stdout == "contents\n"

    def test_no_real_subprocess(self):
        """FakeExecutor must not touch the system: garbage commands succeed."""
        ex = FakeExecutor()
        r = ex.run("rm -rf / --no-preserve-root")
        assert r.status is ExecStatus.successful


class TestRunProcessExtraEnv:
    def test_extra_env_merges_over_inherited_environment(self):
        from compoundops.executor._proc import run_process

        result = run_process(["/bin/sh", "-c", "echo x=$X path=$PATH"],
                             command="probe", host="local", timeout=5,
                             extra_env={"X": "marked"})
        assert result.ok
        assert result.stdout.strip().startswith("x=marked path=/")


class TestLocalExecutorWorkdir:
    """explicit cwd wins, else the executor's workdir applies
    (mirror of SSHExecutor's `cwd or spec.workdir`)."""

    def test_default_construction_keeps_workdir_none(self):
        assert LocalExecutor().workdir is None

    def test_relative_command_resolves_in_workdir(self, tmp_path):
        (tmp_path / "marker.txt").write_text("proj-root\n")
        ex = LocalExecutor(workdir=str(tmp_path))
        r = ex.run("cat marker.txt")
        assert r.status is ExecStatus.successful
        assert r.stdout.strip() == "proj-root"

    def test_explicit_cwd_wins_over_workdir(self, tmp_path):
        (tmp_path / "a").mkdir(); (tmp_path / "b").mkdir()
        (tmp_path / "a" / "m.txt").write_text("A\n")
        (tmp_path / "b" / "m.txt").write_text("B\n")
        ex = LocalExecutor(workdir=str(tmp_path / "a"))
        r = ex.run("cat m.txt", cwd=str(tmp_path / "b"))
        assert r.stdout.strip() == "B"

    def test_no_workdir_inherits_invoking_cwd(self, tmp_path, monkeypatch):
        monkeypatch.chdir(tmp_path)
        (tmp_path / "here.txt").write_text("here\n")
        assert LocalExecutor().run("cat here.txt").stdout.strip() == "here"


class TestFactoryLocalWorkdir:
    """the factory wires the manifest root into local executors."""

    def test_local_executor_gets_project_root(self, tmp_path):
        from compoundops.executor.factory import make_executor
        from compoundops.models.manifest import EnvironmentSpec

        env = EnvironmentSpec(name="dev", type="local")
        ex = make_executor(env, project_root=tmp_path)
        assert isinstance(ex, LocalExecutor)
        assert ex.workdir == str(tmp_path)

    def test_local_executor_without_project_root_keeps_none(self):
        from compoundops.executor.factory import make_executor
        from compoundops.models.manifest import EnvironmentSpec

        assert make_executor(EnvironmentSpec(name="dev", type="local")).workdir is None

    def test_ssh_executor_ignores_project_root(self, tmp_path):
        from compoundops.executor.factory import make_executor
        from compoundops.executor.ssh import SSHExecutor
        from compoundops.models.manifest import EnvironmentSpec

        env = EnvironmentSpec(name="test", type="ssh", host="h")
        assert isinstance(make_executor(env, project_root=tmp_path), SSHExecutor)

    def test_make_run_executor_wires_project_root(self, tmp_project):
        from compoundops.executor.factory import make_run_executor
        from compoundops.manifest.loader import load_manifest
        from compoundops.run.recorder import RunRecorder
        from compoundops.safety.policy import SafetyMode

        manifest = load_manifest(tmp_project)
        recorder = RunRecorder.create(
            root=tmp_project, project=manifest.project.name,
            environment="dev", task="health", mode="read",
        )
        stack = make_run_executor(manifest, "dev", SafetyMode.read, recorder)
        local = stack.inner.inner  # Guarded -> Logging -> Local
        assert isinstance(local, LocalExecutor)
        assert local.workdir == str(tmp_project)
