"""Tests for deploy's recall + preflight injection (the Demo C mechanism)."""

from pathlib import Path

import yaml

from compoundops.executor.fake import FakeExecutor
from compoundops.manifest.loader import load_manifest
from compoundops.models.run import RunStatus
from compoundops.run.recorder import RunRecorder
from compoundops.safety.policy import SafetyMode
from compoundops.workflow.base import WorkflowContext
from compoundops.workflow.deploy import run as run_deploy

from test_workflows import make_ctx

CANN_EXP = """\
id: EXP-0001
title: vector-search fails without CANN runtime env
task: deploy
components: [vector-search]
environments: [test, prod]
symptoms: [service start failed, libascendcl.so not found]
tags: [cann]
severity: high
root_cause: CANN runtime library path missing
resolution: restore CANN runtime env
verification: [service started]
prevention: [check CANN_HOME before deploy]
preflight_checks:
  - check: test -n "$CANN_HOME"
    note: CANN runtime env must be present
status: verified
created: 2026-09-19
updated: 2026-09-19
verified_at: 2026-09-19
---
body
"""


def seed_experience(tmp_project: Path, frontmatter: str) -> None:
    d = tmp_project / ".ops" / "knowledge" / "experiences"
    d.mkdir(parents=True, exist_ok=True)
    exp_id = [ln.split(":")[1].strip() for ln in frontmatter.splitlines()
              if ln.startswith("id:")][0]
    (d / f"{exp_id}.md").write_text(f"---\n{frontmatter}---\n\nbody")


class TestRecallStep:
    def test_deploy_plan_lists_known_risks(self, tmp_project):
        seed_experience(tmp_project, CANN_EXP)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.plan)
        result = run_deploy(ctx)
        risks = result.payload["plan"]["known_risks"]
        assert any(r["id"] == "EXP-0001" for r in risks)
        risk = next(r for r in risks if r["id"] == "EXP-0001")
        assert risk["severity"] == "high"
        assert "CANN_HOME" in " ".join(risk["prevention"])
        # run record remembers what was recalled
        data = __import__("yaml").safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert "EXP-0001" in data["recalled_experiences"]

    def test_candidates_visible_but_not_risks(self, tmp_project, healthy_http):
        seed_experience(tmp_project, CANN_EXP.replace("status: verified", "status: candidate")
                        .replace("verified_at: 2026-09-19\n", ""))
        ex = FakeExecutor(healthy_http)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        assert "EXP-0001" in result.human_text()
        assert "unverified" in result.human_text()
        import yaml
        data = yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert "EXP-0001" in data["recalled_experiences"]
        # the candidate's preflight check must NOT have run
        assert not any("CANN_HOME" in c.command for c in ex.calls)
        assert any("deploy.sh" in c.command for c in ex.calls)

    def test_plan_mode_lists_candidates_separately_from_risks(self, tmp_project):
        seed_experience(tmp_project, CANN_EXP.replace("status: verified", "status: candidate")
                        .replace("verified_at: 2026-09-19\n", ""))
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.plan)
        result = run_deploy(ctx)
        assert result.payload["plan"]["known_risks"] == []
        assert result.payload["plan"]["candidate_experiences"][0]["id"] == "EXP-0001"
        assert "diagnose" in result.human_text()

    def test_recall_step_detail_separates_verified_and_candidates(self, tmp_project):
        seed_experience(tmp_project, CANN_EXP)
        seed_experience(tmp_project, CANN_EXP.replace("id: EXP-0001", "id: EXP-0002")
                        .replace("status: verified", "status: candidate")
                        .replace("verified_at: 2026-09-19\n", ""))
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.plan)
        run_deploy(ctx)
        import yaml
        data = yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        recall = next(s for s in data["steps"] if s["name"] == "recall")
        assert "1 verified, 1 candidate(s) recalled" in recall["detail"]


class TestPreflightStep:
    def test_passing_preflight_proceeds(self, tmp_project, healthy_http):
        seed_experience(tmp_project, CANN_EXP.replace(
            'check: test -n "$CANN_HOME"', 'check: "true"'))
        ex = FakeExecutor(healthy_http)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        assert any("deploy.sh" in c.command for c in ex.calls)
        preflight = result.payload["preflight"]
        assert preflight and preflight[0]["status"] == "PASS"

    def test_failing_high_severity_check_blocks_apply(self, tmp_project):
        seed_experience(tmp_project, CANN_EXP.replace(
            'check: test -n "$CANN_HOME"', 'check: "false"'))
        ex = FakeExecutor(policy=lambda c: 1 if c == "false" else 0)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex)
        result = run_deploy(ctx)
        assert result.status is RunStatus.blocked
        assert result.exit_code == 2
        assert "EXP-0001" in result.human_text()
        assert not any("deploy.sh" in c.command for c in ex.calls)

    def test_accept_risks_overrides_block(self, tmp_project, healthy_http):
        seed_experience(tmp_project, CANN_EXP.replace(
            'check: test -n "$CANN_HOME"', 'check: "false"'))
        ex = FakeExecutor(healthy_http, policy=lambda c: 1 if c == "false" else 0)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex,
                       accept_risks=True)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        assert any("deploy.sh" in c.command for c in ex.calls)

    def test_failing_medium_severity_warns_but_proceeds(self, tmp_project, healthy_http):
        seed_experience(tmp_project, CANN_EXP.replace(
            'check: test -n "$CANN_HOME"', 'check: "false"')
            .replace("severity: high", "severity: medium"))
        ex = FakeExecutor(healthy_http, policy=lambda c: 1 if c == "false" else 0)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        preflight = result.payload["preflight"]
        assert preflight[0]["status"] == "FAIL"

    def test_plan_mode_shows_failing_check_without_blocking(self, tmp_project):
        seed_experience(tmp_project, CANN_EXP.replace(
            'check: test -n "$CANN_HOME"', 'check: "false"'))
        ex = FakeExecutor(policy=lambda c: 1 if c == "false" else 0)
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.plan, executor=ex)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        assert result.payload["preflight"][0]["status"] == "FAIL"
        assert "EXP-0001" in result.human_text()


class TestVersionCapture:
    MANIFEST_WITH_VERSION = None  # built inline below

    def _project(self, tmp_path):
        ops = tmp_path / ".ops"
        ops.mkdir(exist_ok=True)
        (ops / "project-ops.yaml").write_text(
            "project: {name: v, version_command: \"docker inspect -f "
            "'{{.Image}}' web\"}\n"
            "environments: {dev: {type: local}}\n"
            "deploy: {command: ./scripts/deploy.sh, timeout: 60}\n")
        return tmp_path

    def test_version_captured_to_run_record(self, tmp_path):
        self._project(tmp_path)
        ex = FakeExecutor(script={
            "./scripts/deploy.sh": (0, "deployed"),
            "docker inspect -f '{{.Image}}' web": (0,
                "sha256:abc123def456\nCreated: now\n"),
        })
        ctx = make_ctx(tmp_path, "deploy", SafetyMode.apply, executor=ex)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        data = yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert data["artifact_version"] == "sha256:abc123def456"
        version_ev = ctx.recorder.run_dir / "evidence" / "version.txt"
        assert "sha256:abc123def456" in version_ev.read_text()
        step = next(s for s in data["steps"] if s["name"] == "version")
        assert step["evidence"] == ["version.txt"]

    def test_version_failure_does_not_block_deploy(self, tmp_path):
        self._project(tmp_path)
        ex = FakeExecutor(script={
            "./scripts/deploy.sh": (0, "deployed"),
            "docker inspect -f '{{.Image}}' web": (1, "", "no such container"),
        })
        ctx = make_ctx(tmp_path, "deploy", SafetyMode.apply, executor=ex)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        data = yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert data["artifact_version"] is None
        step = next(s for s in data["steps"] if s["name"] == "version")
        assert step["status"] == "failed"

    def test_no_version_command_no_step(self, tmp_project):
        ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply)
        result = run_deploy(ctx)
        assert result.exit_code == 0
        data = yaml.safe_load((ctx.recorder.run_dir / "run.yaml").read_text())
        assert not any(s["name"] == "version" for s in data["steps"])


def test_reviewed_experience_never_approves_production(tmp_project):
    seed_experience(tmp_project, CANN_EXP)
    ex = FakeExecutor()
    ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex,
                   env_name="prod", approve=True)
    result = run_deploy(ctx)
    assert result.exit_code == 2 and "compoundops approve" in result.human_text()
    assert any("CANN_HOME" in c.command for c in ex.calls)
    assert not any("deploy.sh" in c.command for c in ex.calls)


def test_no_block_without_match_or_executable_check(tmp_project, healthy_http):
    seed_experience(tmp_project, CANN_EXP.replace("task: deploy", "task: diagnose")
                    .replace("[vector-search]", "[unrelated]"))
    seed_experience(tmp_project, CANN_EXP.replace("EXP-0001", "EXP-0002")
                    .split("preflight_checks:")[0] + "status: verified\nverified_at: 2026-09-19\n")
    ex = FakeExecutor(healthy_http, policy=lambda c: 1 if "CANN_HOME" in c else 0)
    result = run_deploy(make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex))
    assert result.exit_code == 0 and result.payload["preflight"] == []
    assert not any("CANN_HOME" in c.command for c in ex.calls)


def test_unreviewed_hits_do_not_displace_verified_preflight(tmp_project):
    for n in range(1, 6):
        seed_experience(tmp_project, CANN_EXP.replace("EXP-0001", f"EXP-{n:04}")
                        .replace("status: verified", "status: candidate")
                        .replace("verified_at: 2026-09-19\n", ""))
    seed_experience(tmp_project, CANN_EXP.replace("EXP-0001", "EXP-0006"))
    ex = FakeExecutor(policy=lambda c: 1 if "CANN_HOME" in c else 0)
    result = run_deploy(make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex))
    assert result.exit_code == 2
    assert [p["experience"] for p in result.payload["preflight"]] == ["EXP-0006"]
    assert not any("deploy.sh" in c.command for c in ex.calls)


def test_preflight_uses_verified_snapshot_even_if_store_changes(tmp_project):
    seed_experience(tmp_project, CANN_EXP)

    def change_during_inspection(command):
        if command == "mysqladmin ping":
            seed_experience(tmp_project, CANN_EXP.replace("status: verified", "status: candidate")
                            .replace("verified_at: 2026-09-19\n", "")
                            .replace('test -n "$CANN_HOME"', 'echo candidate'))
        return 1 if "CANN_HOME" in command else 0

    ex = FakeExecutor(policy=change_during_inspection)
    result = run_deploy(make_ctx(tmp_project, "deploy", SafetyMode.apply, executor=ex))
    assert not any(c.command == "echo candidate" for c in ex.calls)
    assert result.exit_code == 2
    assert result.payload["preflight"][0]["check"] == 'test -n "$CANN_HOME"'
