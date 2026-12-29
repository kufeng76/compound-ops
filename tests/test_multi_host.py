"""Multi-host executor routing: services declaring a host role
are probed/logged through that role's executor; env-scoped work (actions,
dependencies, facts, disk) stays on the primary target."""

from pathlib import Path

import yaml

from compoundops.executor.fake import FakeExecutor
from compoundops.manifest.loader import load_manifest
from compoundops.models.run import RunStatus
from compoundops.run.recorder import RunRecorder
from compoundops.safety.policy import SafetyMode
from compoundops.workflow.base import WorkflowContext

MULTI_HOST_MANIFEST = """\
project:
  name: multi

environments:
  dev:
    type: local
  test:
    type: ssh
    host: test-host
    user: deploy
    workdir: /srv/multi
    hosts:
      web:
        host: web-host
        user: deploy
      compute:
        host: compute-host
        user: ops
        workdir: /srv/gpu

services:
  api:
    type: process
    health: {type: port, port: 8000}
  vector-search:
    type: process
    host: compute
    health: {type: process, pattern: vector_search}
    logs:
      command: docker logs --tail 50 vector

dependencies: []

test:
  command: ./scripts/test.sh
deploy:
  command: ./scripts/deploy.sh
rollback:
  command: ./scripts/rollback.sh
"""


def multi_project(tmp_path: Path) -> Path:
    ops = tmp_path / ".ops"
    ops.mkdir()
    (ops / "project-ops.yaml").write_text(MULTI_HOST_MANIFEST)
    return tmp_path


def make_multi_ctx(
    tmp_path: Path, task: str = "health", mode: SafetyMode = SafetyMode.read,
    default_ex: FakeExecutor | None = None,
    compute_ex: FakeExecutor | None = None,
    web_ex: FakeExecutor | None = None,
    **options,
) -> WorkflowContext:
    project = multi_project(tmp_path)
    manifest = load_manifest(project)
    recorder = RunRecorder.create(
        root=project, project=manifest.project.name, environment="test",
        task=task, mode=mode.value)
    default = default_ex or FakeExecutor()
    compute = compute_ex or FakeExecutor()
    executors = {None: default, "web": web_ex or FakeExecutor(),
                 "compute": compute}
    return WorkflowContext(
        manifest=manifest, env_name="test", mode=mode,
        executor=default, recorder=recorder, executors=executors,
        options=options)


class TestFactoryRoleMap:
    def test_builds_default_plus_each_role(self, tmp_path):
        from compoundops.executor.factory import make_role_run_executors

        project = multi_project(tmp_path)
        manifest = load_manifest(project)
        recorder = RunRecorder.create(
            root=project, project=manifest.project.name,
            environment="test", task="health", mode="read")
        ex_map = make_role_run_executors(
            manifest, "test", SafetyMode.read, recorder)
        assert set(ex_map) == {None, "web", "compute"}
        recorder.finish(RunStatus.successful)


class TestContextRouting:
    def test_executor_for_routes_by_service_role(self, tmp_path):
        ctx = make_multi_ctx(tmp_path)
        svc = ctx.manifest.services["vector-search"]
        api = ctx.manifest.services["api"]
        assert ctx.executor_for(svc) is ctx.executors["compute"]
        assert ctx.executor_for(api) is ctx.executors[None]

    def test_executor_for_falls_back_without_map(self, tmp_path):
        ctx = make_multi_ctx(tmp_path)
        ctx.executors = None
        svc = ctx.manifest.services["vector-search"]
        assert ctx.executor_for(svc) is ctx.executor


class TestHealthRouting:
    def test_service_probes_routed_by_role(self, tmp_path):
        from compoundops.workflow.health import run as run_health

        default = FakeExecutor()
        compute = FakeExecutor()
        ctx = make_multi_ctx(tmp_path, default_ex=default, compute_ex=compute)
        result = run_health(ctx)
        cmds_default = [c.command for c in default.calls]
        cmds_compute = [c.command for c in compute.calls]
        assert any("8000" in c for c in cmds_default)          # api on primary
        assert any("vector_search" in c for c in cmds_compute)  # vector on compute
        assert not any("vector_search" in c for c in cmds_default)
        assert not any("8000" in c for c in cmds_compute)

    def test_health_report_labels_service_host_role(self, tmp_path):
        from compoundops.workflow.health import run as run_health

        ctx = make_multi_ctx(tmp_path)
        result = run_health(ctx)
        by_name = {s["name"]: s for s in result.payload["services"]}
        assert by_name["vector-search"]["host"] == "compute"
        assert by_name["api"]["host"] == ""
        assert "[compute]" in result.human_text()


class TestVerifyRouting:
    def test_log_scan_routed_by_role(self, tmp_path):
        from compoundops.workflow.verify import run as run_verify

        default = FakeExecutor()
        compute = FakeExecutor(policy=lambda c: (0, "", "ERROR vector boom")
                               if "docker logs" in c else 0)
        ctx = make_multi_ctx(tmp_path, task="verify",
                             default_ex=default, compute_ex=compute)
        result = run_verify(ctx)
        assert any("docker logs" in c.command for c in compute.calls)
        assert not any("docker logs" in c.command for c in default.calls)
        finding = next(f for f in result.payload["log_findings"]
                       if f["service"] == "vector-search")
        assert "vector boom" in finding["lines"][0]
        assert result.payload["status"] == "DEGRADED"


class TestDiagnoseRouting:
    def test_service_probes_and_logs_routed_facts_stay_primary(self, tmp_path):
        from compoundops.workflow.diagnose import run as run_diagnose

        default = FakeExecutor()
        compute = FakeExecutor(policy=lambda c: (0, "container restarting")
                               if "docker logs" in c else 0)
        ctx = make_multi_ctx(tmp_path, task="diagnose",
                             default_ex=default, compute_ex=compute,
                             symptom="vector down")
        result = run_diagnose(ctx)
        assert any("docker logs" in c.command for c in compute.calls)
        assert any("vector_search" in c.command for c in compute.calls)
        # env-level facts (os/disk/memory) run on the primary target only
        assert any("uname" in c.command for c in default.calls)
        assert not any("uname" in c.command for c in compute.calls)
        svc = next(s for s in result.payload["services"]
                   if s["name"] == "vector-search")
        assert svc["host"] == "compute"
        assert "container restarting" in svc["logs"][0]["tail"]


class TestDeployRouting:
    def test_failure_logs_collected_from_role_executor(self, tmp_path):
        from compoundops.workflow.deploy import run as run_deploy

        # deploy command fails on the primary target
        default = FakeExecutor(policy=lambda c: 1 if "deploy.sh" in c else 0)
        compute = FakeExecutor(policy=lambda c: (0, "Error: [Errno 13] denied")
                               if "docker logs" in c else 0)
        ctx = make_multi_ctx(tmp_path, task="deploy", mode=SafetyMode.apply,
                             default_ex=default, compute_ex=compute)
        result = run_deploy(ctx)
        assert result.status is RunStatus.failed
        assert any("docker logs" in c.command for c in compute.calls)
        assert not any("docker logs" in c.command for c in default.calls)
        logs_evidence = (ctx.recorder.run_dir / "evidence"
                         / "service-vector-search-logs.txt")
        assert logs_evidence.exists()
        assert "denied" in logs_evidence.read_text()

    def test_post_deploy_health_routed(self, tmp_path):
        from compoundops.workflow.deploy import run as run_deploy

        default = FakeExecutor()  # deploy succeeds
        compute = FakeExecutor(policy=lambda c: 1 if "pgrep" in c else 0)
        ctx = make_multi_ctx(tmp_path, task="deploy", mode=SafetyMode.apply,
                             default_ex=default, compute_ex=compute)
        result = run_deploy(ctx)
        # vector probe ran on compute and failed -> post-deploy FAILED
        assert result.status is RunStatus.failed
        health = result.payload["health"]
        svc = next(s for s in health["services"]
                   if s["name"] == "vector-search")
        assert svc["status"] == "FAILED" and svc["host"] == "compute"
        assert any("vector_search" in c.command for c in compute.calls)


class TestCliDispatchRouting:
    def test_health_cli_routes_vector_to_compute_host(self, tmp_path, monkeypatch):
        """End-to-end through main(): patch only the SSH transport layer and
        assert each probe executed on the right host."""
        from compoundops.cli.main import main
        from compoundops.executor import ssh as ssh_mod
        from compoundops.models.execution import CommandResult, ExecStatus

        executed: list[tuple[str, str]] = []  # (spec.host, command)

        def fake_run(self, command, *, timeout=300, cwd=None, env=None):
            executed.append((self.spec.host, command))
            return CommandResult(
                command=command, argv=None, host=self.host,
                status=ExecStatus.successful, exit_code=0,
                stdout="", stderr="", started_at="t", finished_at="t",
                duration_s=0.0)

        monkeypatch.setattr(ssh_mod.SSHExecutor, "run", fake_run)

        project = multi_project(tmp_path)
        code = main(["health", "--env", "test", "--project-dir", str(project)])
        assert code == 0
        hosts_by_cmd = {cmd: host for host, cmd in executed}
        assert hosts_by_cmd.get(
            "exec pgrep -f vector_search") == "compute-host"
        assert hosts_by_cmd.get("nc -z 127.0.0.1 8000") == "test-host"
        assert hosts_by_cmd.get("df -h .") == "test-host"
