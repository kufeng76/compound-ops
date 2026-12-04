"""CLI smoke tests: help gates, init scaffolding, stub workflows, exit codes."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"

SUBCOMMANDS = [
    "inspect", "test", "deploy", "verify", "health", "diagnose",
    "recall", "learn", "init", "experience", "rollback", "feedback", "run",
]


def run_cli(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "PYTHONPATH": str(SRC)}
    return subprocess.run(
        [sys.executable, "-m", "compoundops", *args],
        cwd=cwd, env=env, capture_output=True, text=True, timeout=60,
    )


class TestHelpGates:
    def test_prog_help_exits_zero(self, tmp_path):
        proc = run_cli(["--help"], tmp_path)
        assert proc.returncode == 0
        assert "compoundops" in proc.stdout

    @pytest.mark.parametrize("sub", SUBCOMMANDS)
    def test_every_subcommand_help_exits_zero(self, tmp_path, sub):
        proc = run_cli([sub, "--help"], tmp_path)
        assert proc.returncode == 0, proc.stderr


class TestInit:
    def test_scaffolds_manifest(self, tmp_path):
        proc = run_cli(["init"], tmp_path)
        assert proc.returncode == 0, proc.stderr
        manifest = tmp_path / ".ops" / "project-ops.yaml"
        assert manifest.is_file()
        # the scaffolded manifest must itself be valid
        from compoundops.manifest.loader import load_manifest
        load_manifest(tmp_path)

    def test_refuses_overwrite_without_force(self, tmp_path):
        run_cli(["init"], tmp_path)
        proc = run_cli(["init"], tmp_path)
        assert proc.returncode != 0
        assert "exists" in (proc.stdout + proc.stderr)

    def test_force_overwrites(self, tmp_path):
        run_cli(["init"], tmp_path)
        proc = run_cli(["init", "--force"], tmp_path)
        assert proc.returncode == 0, proc.stderr


class TestWorkflowDispatch:
    def test_health_json_envelope(self, tmp_project):
        # port 8000 is closed on the test machine -> real health run reports FAILED
        proc = run_cli(["health", "--env", "dev", "--json"], tmp_project)
        assert proc.returncode == 1
        payload = json.loads(proc.stdout)
        assert payload["ok"] is False
        assert payload["status"] == "failed"
        assert payload["run"].startswith(str(tmp_project))

    def test_inspect_human_output_mentions_project(self, tmp_project):
        proc = run_cli(["inspect", "--env", "dev"], tmp_project)
        assert proc.returncode == 0
        assert "demo-app" in proc.stdout

    def test_deploy_defaults_to_plan_mode(self, tmp_project):
        proc = run_cli(["deploy", "--env", "dev", "--json"], tmp_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["ok"] is True
        assert payload["data"]["plan"]["commands"]

    def test_invalid_mode_rejected(self, tmp_project):
        proc = run_cli(["deploy", "--mode", "execute"], tmp_project)
        assert proc.returncode == 2  # argparse usage error

    def test_broken_manifest_reported(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir()
        (ops / "project-ops.yaml").write_text("environments: {dev: {type: bogus}}\n")
        proc = run_cli(["health", "--env", "dev", "--json"], tmp_path)
        assert proc.returncode == 3
        payload = json.loads(proc.stdout)
        assert "manifest" in payload["error"].lower()

    def test_rollback_defaults_to_plan_mode(self, tmp_project):
        proc = run_cli(["rollback", "--env", "dev", "--json"], tmp_project)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        payload = json.loads(proc.stdout)
        assert payload["ok"] is True
        assert payload["data"]["rollback"]["executed"] is False

    def test_unknown_env_reported(self, tmp_project):
        proc = run_cli(["health", "--env", "staging", "--json"], tmp_project)
        assert proc.returncode == 3
        payload = json.loads(proc.stdout)
        assert "staging" in payload["error"]

    def test_run_unknown_task_is_config_error(self, tmp_project):
        proc = run_cli(["run", "nope", "--env", "dev", "--json"], tmp_project)
        assert proc.returncode == 3
        payload = json.loads(proc.stdout)
        assert "nope" in payload["error"]

    def test_actor_env_recorded(self, tmp_project, monkeypatch):
        monkeypatch.setenv("COMPOUNDOPS_ACTOR", "agent:codex:9")
        proc = run_cli(["health", "--env", "dev", "--json"], tmp_project)
        run_dir = Path(json.loads(proc.stdout)["run"])
        data = yaml.safe_load((run_dir / "run.yaml").read_text())
        assert data["actor"] == "agent:codex:9"


class TestTemplateParity:
    def test_package_template_matches_repo_template(self):
        from compoundops.manifest.template import template_path

        repo = REPO_ROOT / "templates" / "project-ops.yaml"
        assert repo.read_text() == template_path("default").read_text()
