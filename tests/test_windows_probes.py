import os

import pytest

from compoundops.diagnose.collector import collect_evidence
from compoundops.executor.factory import build_trusted_commands
from compoundops.executor.fake import FakeExecutor
from compoundops.executor.local import LocalExecutor
from compoundops.health import checker
from compoundops.manifest.loader import load_manifest_file
from compoundops.models.manifest import HealthSpec, ServiceSpec
from compoundops.run.recorder import RunRecorder
from compoundops.safety.policy import SafetyMode
from compoundops.workflow import inspect
from compoundops.workflow.base import WorkflowContext


def project(tmp_path):
    path = tmp_path / ".ops/project-ops.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text(r"""
project: {name: mixed}
environments:
  dev:
    type: ssh
    host: primary
    platform: windows
    hosts:
      linux: {host: linux, platform: posix}
services:
  app:
    health: {type: process, pattern: worker}
    logs: {paths: ['C:\项目 [a]\a''b $x.log']}
  other:
    host: linux
    health: {type: port, port: 8000}
    logs: {paths: [api.log]}
""", encoding="utf-8")
    return load_manifest_file(path)


def context(tmp_path):
    rec = RunRecorder.create(tmp_path, project="mixed", environment="dev",
                             task="inspect", mode="read")
    return WorkflowContext(project(tmp_path), "dev", SafetyMode.read, FakeExecutor(),
                           rec, executors={"linux": FakeExecutor()})


def test_windows_facts_are_populated(tmp_path):
    ctx = context(tmp_path)
    ctx.executor.policy = lambda cmd: (0, "85" if "DriveInfo" in cmd else "available")
    data = inspect.run(ctx).payload
    assert data["disk_percent"] == 85
    assert "(unavailable)" not in data["facts"].values()
    report = checker.check_health(ctx.manifest, "dev", ctx.executor, service_executor=ctx.executor_for)
    assert report.overall == "DEGRADED"
    assert report.resources["disk_percent"] == 85
    ctx.executor.policy = lambda cmd: (1, "") if "DriveInfo" in cmd else (0, "")
    report = checker.check_health(ctx.manifest, "dev", ctx.executor, service_executor=ctx.executor_for)
    assert report.resources["disk_percent"] is None and report.warnings


def test_mixed_host_routes_service_and_logs(tmp_path):
    ctx = context(tmp_path)
    inspect.run(ctx)
    linux = ctx.executors["linux"]
    assert [r.command for r in linux.calls] == ["nc -z 127.0.0.1 8000"]
    collect_evidence(ctx.manifest, "dev", ctx.executor, service_executor=ctx.executor_for)
    assert linux.calls[-1].command == "tail -n 50 api.log"
    trusted = build_trusted_commands(ctx.manifest, ctx.env)
    assert all(r.command in trusted for r in ctx.executor.calls)
    assert all(r.command not in trusted for r in linux.calls)
    assert "Get-Content -LiteralPath" in ctx.executor.calls[-1].command


@pytest.mark.parametrize("kind,kwargs,success,failure", [
    ("http", {"url": "http://localhost/"}, (0, "204"), (0, "503")),
    ("port", {"port": 8080}, 0, 1),
    ("process", {"pattern": "worker"}, 0, 1),
    ("command", {"command": "Get-Service sshd"}, 0, 1),
])
def test_service_status(kind, kwargs, success, failure):
    service = ServiceSpec("app", "process", health=HealthSpec(kind, **kwargs))
    for value, status in ((success, "READY"), (failure, "FAILED")):
        ex = FakeExecutor(policy=lambda _: value)
        assert checker.check_service(service, ex, platform="windows").status == status


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_literal_log_tail(tmp_path):
    from compoundops.health.probes import log_tail
    path = tmp_path / "中文 [a]'$(oops).log"
    path.write_text("\n".join(f"消息{i}" for i in range(51)), encoding="utf-8")
    ex = LocalExecutor()
    cmd = log_tail(str(path), "windows")
    result = ex.run(cmd)
    assert result.ok and result.stdout.splitlines() == [f"消息{i}" for i in range(1, 51)]
    path.unlink()
    assert not ex.run(cmd).ok


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_windows_relative_probe_with_brackets_in_cwd(tmp_path):
    from compoundops.health.probes import disk_command, log_tail
    root = tmp_path / "target [a]"
    root.mkdir()
    (root / "test.log").write_text("hello", encoding="utf-8")
    ex = LocalExecutor(workdir=str(root))
    assert ex.run(disk_command(".", "windows")).stdout.strip().isdigit()
    assert ex.run(log_tail("test.log", "windows")).stdout.strip() == "hello"


def test_unreadable_windows_log_is_not_ready(tmp_path):
    from compoundops.workflow import verify
    ctx = context(tmp_path)
    ctx.executor.policy = lambda c: ((1, "", "Access denied") if "Get-Content" in c
                                     else (0, "12"))
    result = verify.run(ctx)
    assert result.payload["status"] == "DEGRADED"
    assert result.payload["log_findings"]


def test_failed_deploy_collects_windows_log_tail(tmp_path):
    from compoundops.workflow.deploy import _collect_service_logs
    ctx = context(tmp_path)
    ctx.executor.policy = lambda _: (0, "ERROR sample")
    filenames = _collect_service_logs(ctx)
    assert "service-app-logs.txt" in filenames
    assert ctx.executor.calls[0].command.startswith("Get-Content -LiteralPath")
    assert ctx.executors["linux"].calls[0].command == "tail -n 50 api.log"


@pytest.mark.skipif(os.name != "nt", reason="Windows PowerShell")
def test_windows_service_and_missing_process():
    ex = LocalExecutor()
    for pattern, ok in (("does-not-exist-ops-72e6", False), (r"python\.exe", True)):
        svc = ServiceSpec("proc", "process", health=HealthSpec("process", pattern=pattern))
        assert ex.run(checker.health_command(svc, platform="windows")).ok is ok
    for name, ok in (("EventLog", True), ("NoSuchService-Ops-72e6", False)):
        command = f"if ((Get-Service -Name '{name}').Status -ne 'Running') {{ exit 1 }}"
        assert ex.run(command).ok is ok


def test_inspect_fails_when_all_core_probes_fail(tmp_path):
    ctx = context(tmp_path)
    ctx.recorder.secret_values = ["sensitive-value"]
    ctx.executor.policy = lambda _: (1, "", "SSH refused sensitive-value")
    result = inspect.run(ctx)
    assert result.exit_code == 1
    assert "SSH refused" in result.human_text()
    assert "sensitive-value" not in str(result.payload) + result.human_text()
    assert (ctx.recorder.run_dir / "status").read_text().strip() == "failed"


def test_verify_log_evidence_is_valid_redacted_json(tmp_path):
    import json
    from compoundops.workflow import verify
    ctx = context(tmp_path)
    ctx.recorder.secret_values = ["示例密钥"]
    ctx.executor.policy = lambda c: ((0, "ERROR token=sample\nERROR 示例密钥")
                                     if "Get-Content" in c else (0, "12"))
    result = verify.run(ctx)
    path = ctx.recorder.run_dir / "evidence/verify.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["log_findings"]
    assert "示例密钥" not in str(data) + str(result.payload)
    assert "token=sample" not in str(data) + str(result.payload)


def test_real_http_content_and_redirect(tmp_path, monkeypatch, capsys):
    import json
    from pathlib import Path
    from compoundops.cli.main import main
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from threading import Thread

    seen = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append(self.path)
            self.send_response(302 if self.path.startswith("/entry") else 200)
            self.send_header("Location", "/login")
            self.end_headers()
            self.wfile.write(b"private-body")

        def log_message(self, *args):
            pass

    for key in ("no_proxy", "NO_PROXY"):
        monkeypatch.setenv(key, "127.0.0.1")
    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            (tmp_path / ".ops").mkdir()
            (tmp_path / ".ops/project-ops.yaml").write_text(f"""
project: {{name: sample}}
environments: {{dev: {{type: local}}}}
services:
  web: {{health: {{type: http, url: '{url}/entry?a=private-query&b=2'}}}}
  api: {{health: {{type: http, url: '{url}/api', contains: available}}}}
  ok: {{health: {{type: http, url: '{url}/ok', contains: private-body}}}}
""")
            assert main(["health", "--project-dir", str(tmp_path), "--json"]) == 1
            doc = json.loads(capsys.readouterr().out)
            assert seen == ["/entry?a=private-query&b=2", "/api", "/ok"]
            assert [s["status"] for s in doc["data"]["services"]] == ["UNKNOWN", "FAILED", "READY"]
            assert doc["data"]["services"][2]["checks"][0]["evidence"] == "http_content"
            run = Path(doc["run"])
            for s in (str(doc), (run / "evidence/health.json").read_text(), (run / "commands.log").read_text()):
                assert "private-" not in s and url not in s
        finally:
            server.shutdown()
            thread.join()


def test_missing_command_is_unknown_locally():
    service = ServiceSpec("worker", "process",
                          health=HealthSpec("command", command="missing-compoundops-72e6"))
    result = checker.check_service(service, LocalExecutor(),
                                   platform="windows" if os.name == "nt" else "posix")
    assert result.status == "UNKNOWN" and result.checks[0].reason == "command_missing"


def test_windows_runtime_errors_differ_from_missing_process():
    process = ServiceSpec("app", "process", health=HealthSpec("process", pattern="["))
    cmd = checker.health_command(process, platform="windows")
    assert "catch { exit 2 }" in cmd
    result = checker.check_service(process, FakeExecutor({cmd: 2}), platform="windows")
    assert result.status == "UNKNOWN"
    if os.name == "nt":
        assert checker.check_service(process, LocalExecutor(), platform="windows").status == "UNKNOWN"


def test_windows_http_timeout_includes_body_reads():
    spec = HealthSpec("http", url="https://example.invalid", contains="ok", timeout=7)
    cmd = checker.health_command(ServiceSpec("api", "process", health=spec), platform="windows")
    assert "$req.ReadWriteTimeout = 7000" in cmd
