"""Tests for secret redaction and run record persistence."""

import os
import re

import pytest
import yaml

from compoundops.executor.local import LocalExecutor
from compoundops.models.run import RunStatus, RunStep
from compoundops.run.recorder import RunLockBlocked, RunRecorder
from compoundops.run.redactor import redact


class TestRedactor:
    def test_key_value_secrets(self):
        out = redact("connect with password=hunter2 and api_key=sk-12345 token: abc123")
        assert "hunter2" not in out
        assert "sk-12345" not in out
        assert "abc123" not in out
        assert out.count("***REDACTED***") >= 3

    def test_bearer_authorization(self):
        out = redact("Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig")
        assert "eyJhbGciOiJIUzI1NiJ9" not in out

    def test_private_key_block(self):
        text = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow...\n-----END RSA PRIVATE KEY-----"
        out = redact(text)
        assert "MIIEow" not in out

    def test_aws_style_access_key(self):
        out = redact("using AKIAIOSFODNN7EXAMPLE as the key")
        assert "AKIAIOSFODNN7EXAMPLE" not in out

    def test_extra_secrets_env_values(self):
        out = redact(
            "export MYSQL_PASSWORD=s3cr3tpw",
            extra_secret_values=["s3cr3tpw"],
        )
        assert "s3cr3tpw" not in out

    def test_plain_text_untouched(self):
        text = "deploy finished in 12s, 3 services healthy, disk 41% used"
        assert redact(text) == text


class TestRunRecorder:
    def test_create_writes_interim_state(self, tmp_project):
        rec = RunRecorder.create(
            root=tmp_project,
            project="demo-app",
            environment="dev",
            task="inspect",
            mode="read",
        )
        assert rec.run_dir.exists()
        assert re.fullmatch(r"run-\d{8}-\d{6}-[0-9a-f]{4}", rec.run_id)
        assert (rec.run_dir / "status").read_text().strip() == "running"
        assert (rec.run_dir / "run.yaml").exists()
        assert (rec.run_dir / "commands.log").exists()
        assert (rec.run_dir / "evidence").is_dir()

    def test_log_command_redacts_and_records_exit(self, tmp_project):
        rec = RunRecorder.create(root=tmp_project, project="demo-app", environment="dev",
                                 task="deploy", mode="apply")
        result = LocalExecutor().run("echo connecting with password=hunter2")
        rec.log_command(result)
        line = (rec.run_dir / "commands.log").read_text()
        assert "hunter2" not in line
        assert "REDACTED" in line
        assert "exit=0" in line

    def test_evidence_written_redacted(self, tmp_project):
        rec = RunRecorder.create(root=tmp_project, project="demo-app", environment="dev",
                                 task="health", mode="read")
        path = rec.add_evidence("health.json", '{"mysql": "up", "token": "abc"}')
        assert path.parent.name == "evidence"
        content = path.read_text()
        assert "up" in content
        assert '"abc"' not in content

    def test_finish_finalizes_record(self, tmp_project):
        rec = RunRecorder.create(root=tmp_project, project="demo-app", environment="test",
                                 task="deploy", mode="plan")
        rec.add_step(RunStep(name="recall", status="successful", detail="3 experiences"))
        rec.finish(
            status=RunStatus.successful,
            problems=["port 8000 already in use"],
            resolution="killed stale process",
            recalled=["EXP-0001"],
        )
        data = yaml.safe_load((rec.run_dir / "run.yaml").read_text())
        for key in ("id", "project", "environment", "task", "mode", "git_commit",
                    "started_at", "finished_at", "status", "steps", "recalled_experiences",
                    "problems", "resolution"):
            assert key in data, f"missing key {key}"
        assert data["status"] == "successful"
        assert data["recalled_experiences"] == ["EXP-0001"]
        assert data["steps"][0]["name"] == "recall"
        assert (rec.run_dir / "status").read_text().strip() == "successful"
        summary = (rec.run_dir / "summary.md").read_text()
        assert "port 8000 already in use" in summary
        assert "demo-app" in summary

    def test_runs_live_under_ops_runs(self, tmp_project):
        rec = RunRecorder.create(root=tmp_project, project="demo-app", environment="dev",
                                 task="test", mode="apply")
        assert rec.run_dir.parent == tmp_project / ".ops" / "runs"


class TestActor:
    def test_actor_recorded_in_run_yaml_and_summary(self, tmp_path):
        rec = RunRecorder.create(root=tmp_path, project="p", environment="dev",
                                 task="health", mode="read", actor="agent:claude:x1")
        rec.finish(RunStatus.successful)
        data = yaml.safe_load((rec.run_dir / "run.yaml").read_text())
        assert data["actor"] == "agent:claude:x1"
        assert "agent:claude:x1" in (rec.run_dir / "summary.md").read_text()

    def test_actor_defaults_to_unknown(self, tmp_path):
        rec = RunRecorder.create(root=tmp_path, project="p", environment="dev",
                                 task="health", mode="read")
        rec.finish(RunStatus.successful)
        data = yaml.safe_load((rec.run_dir / "run.yaml").read_text())
        assert data["actor"] == "unknown"


class TestApplyRunLock:
    """one apply-mode run per checkout — a local mutex at
    .ops/runs/run.lock. Read-mode runs never lock; stale locks (dead pid)
    are stolen with a note; foreign-host locks block for manual review."""

    def _create(self, tmp_project, mode="apply", task="deploy"):
        return RunRecorder.create(
            root=tmp_project, project="demo", environment="test",
            task=task, mode=mode)

    def _lock_path(self, tmp_project):
        return tmp_project / ".ops" / "runs" / "run.lock"

    def test_apply_create_writes_lock(self, tmp_project):
        import json as _json
        rec = self._create(tmp_project)
        lock = _json.loads(self._lock_path(tmp_project).read_text())
        assert lock["run_id"] == rec.run_id
        assert lock["task"] == "deploy" and lock["pid"] == os.getpid()

    def test_second_apply_blocked_while_first_running(self, tmp_project):
        self._create(tmp_project, task="first")
        with pytest.raises(RunLockBlocked, match="first"):
            self._create(tmp_project, task="second")

    def test_read_mode_never_locks(self, tmp_project):
        self._create(tmp_project, mode="read")
        assert not self._lock_path(tmp_project).exists()

    def test_finish_releases_lock(self, tmp_project):
        rec = self._create(tmp_project)
        rec.finish(RunStatus.successful)
        assert not self._lock_path(tmp_project).exists()

    def test_stale_dead_pid_lock_stolen(self, tmp_project):
        import json as _json, subprocess, socket
        proc = subprocess.Popen(["sleep", "5"])
        proc.terminate()
        proc.wait()
        lock = self._lock_path(tmp_project)
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(_json.dumps({
            "run_id": "run-old", "pid": proc.pid,
            "host": socket.gethostname(), "task": "ghost",
            "environment": "test", "started_at": "2026-10-21T00:00:00+00:00"}))
        rec = self._create(tmp_project)  # must not raise
        stolen = _json.loads(lock.read_text())
        assert stolen["run_id"] == rec.run_id

    def test_foreign_host_lock_blocks(self, tmp_project):
        import json as _json
        lock = self._lock_path(tmp_project)
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text(_json.dumps({
            "run_id": "run-x", "pid": 1, "host": "other-machine",
            "task": "remote", "environment": "prod",
            "started_at": "2026-10-21T00:00:00+00:00"}))
        with pytest.raises(RunLockBlocked, match="other-machine"):
            self._create(tmp_project)


class TestApprovalRecords:
    def test_record_approval_land_in_run_yaml(self, tmp_project):
        import yaml as _yaml
        rec = RunRecorder.create(root=tmp_project, project="demo",
                                 environment="prod", task="deploy",
                                 mode="apply")
        rec.record_approval({"digest": "abc123deadbeef0012", "actor": "alice",
                             "at": rec.started_at})
        rec.finish(RunStatus.successful)
        data = _yaml.safe_load((rec.run_dir / "run.yaml").read_text())
        assert data["approvals"] == [
            {"digest": "abc123deadbeef0012", "actor": "alice",
             "at": rec.started_at}]
