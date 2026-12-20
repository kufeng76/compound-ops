"""CLI integration tests: workflows end-to-end with real local scripts."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_cli import REPO_ROOT, SRC, run_cli


def assert_ready_or_disk_only(payload_data: dict) -> None:
    """Assert READY; tolerate DEGRADED caused only by this build host's own
    disk usage (hardcoded 85% resource warning, host-coupled until v0.3.0)."""
    assert all(s["status"] == "READY" for s in payload_data.get("services") or [])
    warnings = payload_data.get("warnings") or []
    if not warnings:
        assert payload_data["overall"] == "READY"
        return
    assert payload_data["overall"] == "DEGRADED", payload_data
    assert all(w.startswith("disk usage") for w in warnings), warnings


@pytest.fixture
def local_project(tmp_path: Path) -> Path:
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    for name, body in {
        "test.sh": '#!/bin/sh\necho "unit ok"\ntouch .test-ran-marker\n',
        "deploy.sh": '#!/bin/sh\necho deployed\ntouch .deploy-ran-marker\n',
        "rollback.sh": '#!/bin/sh\necho rolled back\n',
    }.items():
        path = scripts / name
        path.write_text(body)
        path.chmod(0o755)
    ops = tmp_path / ".ops"
    ops.mkdir()
    (ops / "project-ops.yaml").write_text(
        "project: {name: cli-demo}\n"
        "environments:\n"
        "  dev: {type: local}\n"
        "  prod: {type: local}\n"
        "services:\n"
        "  api:\n"
        "    type: process\n"
        "    health: {type: command, command: 'true'}\n"
        "dependencies:\n"
        "  - {name: mysql, check: 'true'}\n"
        "test: {command: ./scripts/test.sh, timeout: 60}\n"
        "deploy: {command: ./scripts/deploy.sh, timeout: 60}\n"
        "rollback: {command: ./scripts/rollback.sh}\n"
    )
    return tmp_path


class TestReadWorkflows:
    def test_facts_not_blocked_by_read_guard(self, local_project):
        """Regression: core fact probes must survive READ-mode classification
        (no shell operators; guarded exact-command trust)."""
        proc = run_cli(["inspect", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 0
        facts = json.loads(proc.stdout)["data"]["facts"]
        assert "blocked by READ-mode" not in facts["memory"]
        assert "blocked by READ-mode" not in facts["runtime"]
        assert "Python" in facts["runtime"]

    def test_health_json_ready(self, local_project):
        proc = run_cli(["health", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["ok"] is True
        assert_ready_or_disk_only(payload["data"])
        assert payload["run"].startswith(str(local_project))

    def test_health_human_mentions_ready(self, local_project):
        proc = run_cli(["health", "--env", "dev"], local_project)
        assert proc.returncode == 0
        assert "READY" in proc.stdout

    def test_inspect_json_has_facts(self, local_project):
        proc = run_cli(["inspect", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 0
        payload = json.loads(proc.stdout)
        for key in ("os", "disk", "memory", "runtime"):
            assert key in payload["data"]["facts"]

    def test_verify_ready(self, local_project):
        proc = run_cli(["verify", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 0
        data = json.loads(proc.stdout)["data"]
        assert data["status"] != "FAILED"
        if data["status"] == "DEGRADED":
            assert_ready_or_disk_only(data["health"])


class TestMutatingWorkflows:
    def test_test_workflow_needs_apply(self, local_project):
        proc = run_cli(["test", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 2
        payload = json.loads(proc.stdout)
        assert "apply" in payload["data"]["blocked"]
        assert not (local_project / ".test-ran-marker").exists()

    def test_test_workflow_executes_and_leaves_marker(self, local_project):
        proc = run_cli(["test", "--env", "dev", "--mode", "apply", "--json"], local_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert (local_project / ".test-ran-marker").exists()

    def test_deploy_defaults_to_plan_and_executes_nothing(self, local_project):
        proc = run_cli(["deploy", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert any("deploy.sh" in c["command"] for c in payload["data"]["plan"]["commands"])
        assert not (local_project / ".deploy-ran-marker").exists()

    def test_deploy_apply_executes_and_records_run(self, local_project):
        proc = run_cli(["deploy", "--env", "dev", "--mode", "apply", "--json"], local_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert (local_project / ".deploy-ran-marker").exists()
        payload = json.loads(proc.stdout)
        run_dir = Path(payload["run"])
        assert (run_dir / "run.yaml").exists()
        assert (run_dir / "status").read_text().strip() == "successful"

    def test_deploy_apply_on_prod_blocked_without_approve(self, local_project):
        proc = run_cli(["deploy", "--env", "prod", "--mode", "apply", "--json"], local_project)
        assert proc.returncode == 2
        payload = json.loads(proc.stdout)
        assert "--approve" in payload["data"]["blocked"]
        assert not (local_project / ".deploy-ran-marker").exists()
        run_dir = Path(payload["run"])
        assert (run_dir / "status").read_text().strip() == "blocked"

    def test_deploy_apply_on_prod_with_approve_executes(self, local_project):
        # --approve alone no longer opens the protected gate —
        # seed a human ledger approval bound to the plan digest first
        from compoundops.run.approvals import ApprovalLedger, ledger_path
        from compoundops.run.approvals import plan_digest
        from datetime import datetime, timedelta
        now = datetime.now().astimezone()
        ApprovalLedger(ledger_path(local_project)).append({
            "digest": plan_digest("cli-demo", "prod", "deploy",
                                  "./scripts/deploy.sh"),
            "env": "prod", "task": "deploy", "actor": "alice",
            "at": now.isoformat(timespec="seconds"),
            "expires_at": (now + timedelta(minutes=30))
            .isoformat(timespec="seconds"),
            "consumed": False, "via": "tty"})
        proc = run_cli(
            ["deploy", "--env", "prod", "--mode", "apply", "--approve", "--json"],
            local_project,
        )
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert (local_project / ".deploy-ran-marker").exists()
        # single use: a second identical apply is blocked again
        proc2 = run_cli(
            ["deploy", "--env", "prod", "--mode", "apply", "--approve", "--json"],
            local_project,
        )
        assert proc2.returncode == 2
        assert "compoundops approve --env prod --task deploy --digest" \
            in proc2.stdout

    def test_deploy_failure_writes_output_evidence(self, tmp_path: Path):
        scripts = tmp_path / "scripts"
        scripts.mkdir()
        (scripts / "deploy.sh").write_text('#!/bin/sh\necho "boom" >&2\nexit 1\n')
        (scripts / "deploy.sh").chmod(0o755)
        ops = tmp_path / ".ops"
        ops.mkdir()
        (ops / "project-ops.yaml").write_text(
            "project: {name: fail-demo}\nenvironments: {dev: {type: local}}\n"
            "services: {}\ndeploy: {command: ./scripts/deploy.sh, timeout: 60}\n")
        proc = run_cli(["deploy", "--env", "dev", "--mode", "apply", "--json"], tmp_path)
        assert proc.returncode == 1, proc.stdout + proc.stderr
        run_dir = Path(json.loads(proc.stdout)["run"])
        ev = run_dir / "evidence" / "deploy-output.txt"
        assert "boom" in ev.read_text()
        assert "deploy-output.txt" in (run_dir / "run.yaml").read_text()

    def test_commands_log_records_deploy_command(self, local_project):
        run_cli(["deploy", "--env", "dev", "--mode", "apply", "--json"], local_project)
        logs = list((local_project / ".ops" / "runs").glob("*/commands.log"))
        assert logs
        content = logs[-1].read_text()
        assert "deploy.sh" in content

    def test_rollback_defaults_to_plan_and_executes_nothing(self, local_project):
        proc = run_cli(["rollback", "--env", "dev", "--json"], local_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert "rollback.sh" in payload["data"]["rollback"]["command"]
        assert payload["data"]["rollback"]["executed"] is False

    def test_rollback_apply_executes_and_captures_output(self, local_project):
        proc = run_cli(["rollback", "--env", "dev", "--mode", "apply", "--json"],
                       local_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["data"]["rollback"]["executed"] is True
        run_dir = Path(payload["run"])
        assert "rolled back" in (run_dir / "evidence" / "rollback-output.txt").read_text()


class TestApplyLockCLI:
    def test_concurrent_apply_exits_blocked(self, local_project, tmp_path):
        import json as _json
        import socket
        import subprocess
        holder = subprocess.Popen(["sleep", "30"])
        try:
            lock = local_project / ".ops" / "runs" / "run.lock"
            lock.parent.mkdir(parents=True, exist_ok=True)
            lock.write_text(_json.dumps({
                "run_id": "run-holder", "pid": holder.pid,
                "host": socket.gethostname(), "task": "deploy",
                "environment": "dev", "started_at": "2026-10-21T00:00:00+00:00"}))
            proc = run_cli(["test", "--env", "dev", "--mode", "apply"],
                           local_project)
            assert proc.returncode == 2
            assert "run-holder" in (proc.stderr + proc.stdout)
            assert "another apply run" in (proc.stderr + proc.stdout)
        finally:
            holder.terminate()
            holder.wait()


def test_protected_test_uses_task_specific_single_use_gate(local_project):
    from compoundops.run.approvals import ApprovalLedger, ledger_path, plan_digest
    from test_approvals import _entry

    marker = local_project / ".test-ran-marker"
    args = ["test", "--env", "prod", "--mode", "apply", "--json"]
    denied = run_cli(args, local_project)
    assert denied.returncode == 2 and not marker.exists()
    digest = plan_digest("cli-demo", "prod", "test", "./scripts/test.sh")
    assert digest in denied.stdout
    ledger = ApprovalLedger(ledger_path(local_project))
    ledger.append(_entry(digest=digest, task="deploy"))
    args.append("--approve")
    assert run_cli(args, local_project).returncode == 2 and not marker.exists()
    ledger.append(_entry(digest=digest, task="test"))
    ok = run_cli(args, local_project)
    assert ok.returncode == 0 and marker.exists()
    run_dir = Path(json.loads(ok.stdout)["run"])
    import yaml
    assert yaml.safe_load((run_dir / "run.yaml").read_text())["approvals"][0]["digest"] == digest
    marker.unlink()
    assert run_cli(args, local_project).returncode == 2 and not marker.exists()


@pytest.mark.parametrize("mode", ["plan", "apply"])
def test_deploy_preflight_retains_read_guard(local_project, mode):
    from test_deploy_memory import CANN_EXP, seed_experience
    seed_experience(local_project, CANN_EXP.replace('test -n "$CANN_HOME"', './scripts/test.sh'))
    proc = run_cli(["deploy", "--env", "prod", "--mode", mode, "--json"], local_project)
    assert not (local_project / ".test-ran-marker").exists()
    assert not (local_project / ".deploy-ran-marker").exists()
    assert proc.returncode == (0 if mode == "plan" else 2)
    data = json.loads(proc.stdout)["data"]
    assert data["preflight"][0]["status"] == "FAIL"
    if mode == "plan":
        assert data["plan"]["approval_required"] is True


def test_two_person_declaration_protects_named_stage(local_project):
    manifest = local_project / ".ops/project-ops.yaml"
    manifest.write_text(manifest.read_text().replace("dev: {type: local}",
                                                    "stage: {type: local, two_person_approval: true}"))
    result = run_cli(["deploy", "--env", "stage", "--mode", "apply", "--json"], local_project)
    assert result.returncode == 2 and not (local_project / ".deploy-ran-marker").exists()


def test_preflight_respects_read_extension_and_explicit_deny(local_project, monkeypatch):
    from test_deploy_memory import CANN_EXP, seed_experience
    seed_experience(local_project, CANN_EXP.replace('test -n "$CANN_HOME"', 'sh scripts/check.sh'))
    (local_project / "scripts/check.sh").write_text("test -f scripts/deploy.sh\n")
    manifest = local_project / ".ops/project-ops.yaml"
    manifest.write_text(manifest.read_text() + "read_only_commands: [scripts/check.sh]\n")
    args = ["deploy", "--env", "prod", "--json"]
    assert json.loads(run_cli(args, local_project).stdout)["data"]["preflight"][0]["status"] == "PASS"
    policy = local_project / "policy.yaml"
    policy.write_text("deny: ['sh scripts/check.sh']\n")
    monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE", str(policy))
    result = run_cli(args + ["--mode", "apply"], local_project)
    assert result.returncode == 2
    assert json.loads(result.stdout)["data"]["preflight"][0]["status"] == "FAIL"
    assert not (local_project / ".deploy-ran-marker").exists()
