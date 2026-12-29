"""Evidence semantics at the workflow boundary. No real services or SSH required."""
import json
from pathlib import Path

import pytest

from compoundops.cli.main import main
from compoundops.diagnose.collector import collect_evidence, render_report
from compoundops.executor.fake import FakeExecutor
from compoundops.health.checker import check_health
from compoundops.manifest.loader import load_manifest, ManifestError
from compoundops.models.execution import ExecStatus
from compoundops.safety.policy import SafetyMode
from compoundops.workflow import deploy, health, inspect, verify, run_task
from test_workflows import make_ctx


def project(root, text):
    path = root / ".ops/project-ops.yaml"
    path.parent.mkdir(exist_ok=True)
    path.write_text("project: {name: sample}\nenvironments: {dev: {type: local}, "
                    "other: {type: local}}\n" + text, encoding="utf-8")
    return root


@pytest.mark.parametrize("code,db,overall,verified,exit_code", [
    ("302", None, "UNKNOWN", 1, 0),
    ("200", 1, "DEGRADED", 3, 0),
    ("503", 0, "FAILED", 3, 1),
    ("200", 0, "UNKNOWN", 3, 0),
])
def test_partial_evidence_never_green(tmp_path, healthy_disk, code, db, overall, verified, exit_code):
    project(tmp_path, """
services:
  web: {health: {type: http, url: 'http://localhost/'}}
  backup: {}
  schedule: {}
  foreign: {environments: [other]}
dependencies:
  - name: database
""" + ("    check: ping-db\n" if db is not None else ""))
    ex = FakeExecutor({**healthy_disk, "ping-db": db}, policy=lambda _: (0, code))
    ctx = make_ctx(tmp_path, "health", SafetyMode.read, ex)
    result = health.run(ctx)
    data = result.payload
    assert (data["overall"], result.exit_code) == (overall, exit_code)
    assert data["collection"] == "partial"
    assert data["coverage"] == {
        "expected": 5, "attempted": 2 if db is None else 3, "verified": verified,
        "passed": verified - int(exit_code == 1 or db == 1),
        "abnormal": int(exit_code == 1 or db == 1), "unknown": 5 - verified,
        "skipped": 1, "percent": verified * 20,
    }
    assert data["services"][1]["checks"][0]["reason"] == "not_configured"
    assert data["services"][3]["checks"][0]["status"] == "SKIPPED"
    assert data["resources"]["disk_paths"][0]["location"] == "local"
    assert f"{verified}/5" in result.human_text()
    assert "database" in result.human_text() and "local" in result.human_text()
    assert data == json.loads((ctx.recorder.run_dir / "evidence/health.json").read_text())


@pytest.mark.parametrize("body,expected", [
    ("", "UNKNOWN"), ("200oops", "UNKNOWN"), ("000", "UNKNOWN"),
    ("200", "READY"), ("302", "UNKNOWN"), ("401", "FAILED"),
    ("500", "FAILED"), ("503", "FAILED"),
])
def test_status_requires_valid_evidence(tmp_path, healthy_disk, body, expected):
    project(tmp_path, "services: {web: {health: {type: http, url: 'http://localhost/'}}}")
    report = check_health(load_manifest(tmp_path), "dev", FakeExecutor(healthy_disk, lambda _: (0, body)))
    assert report.overall == expected
    if body == "302":
        assert report.collection == "complete"
        assert report.to_dict()["coverage"]["verified"] == 1
        assert report.service("web").checks[0].to_dict()["http_status"] == 302


@pytest.mark.parametrize("config,response,want", [
    ("expected_status: [302]", "302", "READY"),
    ("expected_status: [200]", "302", "FAILED"),
    ("expected_status: [204]", "200", "FAILED"),
    ("contains: working", "private-data\n200", "FAILED"),
    ("contains: working", "working\n200", "READY"),
    ("contains: working", "200", "UNKNOWN"),
])
@pytest.mark.parametrize("platform", ["posix", "windows"])
def test_http_policy(tmp_path, config, response, want, platform):
    from compoundops.health.checker import check_service
    project(tmp_path, "services: {web: {health: {type: http, url: 'https://private.invalid/page', "
            "timeout: 3, " + config + "}}}")
    service = load_manifest(tmp_path).services["web"]
    result = check_service(service, FakeExecutor(policy=lambda _: (0, response)), platform=platform)
    assert result.status == want
    assert "private" not in str(result.to_dict())


@pytest.mark.parametrize("option", ["timeout: 0", "timeout: true", "expected_status: []",
                                    "expected_status: [600]", "contains: ''", "contains: true"])
def test_invalid_http_policy(tmp_path, option):
    project(tmp_path, "services: {web: {health: {type: http, url: 'http://localhost/', " + option + "}}}")
    with pytest.raises(ManifestError):
        load_manifest(tmp_path)


@pytest.mark.parametrize("status,code,reason", [
    ("failed", -9, "execution_error"), ("failed", 127, "command_missing"), ("error", None, "execution_error"),
    ("timeout", None, "timeout"), ("error", 255, "transport"),
])
def test_absent_evidence_preserves_service_failure_exit(tmp_path, status, code, reason):
    project(tmp_path, """
services: {worker: {health: {type: command, command: check-worker}}}
dependencies: [{name: db, check: check-db}]
""")
    class Unavailable(FakeExecutor):
        def run(self, command, **kwargs):
            result = super().run(command, **kwargs)
            result.status, result.exit_code = ExecStatus(status), code
            result.stderr = "private failure"
            return result

    ctx = make_ctx(tmp_path, "health", SafetyMode.read, Unavailable())
    result = health.run(ctx)
    data = result.payload
    assert data["overall"] == "UNKNOWN" and result.exit_code == 1
    assert data["collection"] == "unavailable" and data["coverage"]["verified"] == 0
    for item in (data["dependencies"][0]["check"], data["services"][0]["checks"][0],
                 data["resources"]["disk_paths"][0]):
        assert item["status"] == "UNKNOWN" and item["reason"] == reason and item["next_step"]
    assert "private" not in str(data)


@pytest.mark.parametrize("workflow", [health, verify])
@pytest.mark.parametrize("required,code,overall,strict_exit", [
    ("true", 0, "READY", 0), ("true", 1, "DEGRADED", 1),
    ("false", 1, "DEGRADED", 0), ("true", 127, "UNKNOWN", 1),
    ("false", 127, "UNKNOWN", 0),
])
def test_required_gate(tmp_path, healthy_disk, workflow, required, code, overall, strict_exit):
    project(tmp_path, """
services: {api: {health: {type: command, command: check-api}}}
dependencies: [{name: db, check: ping-db, required: """ + required + "}]")
    for strict, expected in [(False, 0), (True, strict_exit)]:
        ctx = make_ctx(tmp_path, workflow.__name__.split(".")[-1], SafetyMode.read,
                       FakeExecutor({**healthy_disk, "ping-db": code}), strict=strict)
        result = workflow.run(ctx)
        report = result.payload.get("health", result.payload)
        assert report["overall"] == overall
        assert report["required_ready"] is (strict_exit == 0)
        assert result.exit_code == expected


def test_scoped_out_and_implicit_disk_cannot_certify_system(tmp_path, healthy_disk):
    project(tmp_path, "services: {absent: {environments: [other]}}")
    ctx = make_ctx(tmp_path, "health", SafetyMode.read, FakeExecutor(healthy_disk), strict=True)
    result = health.run(ctx)
    assert result.exit_code == 1 and result.payload["overall"] == "UNKNOWN"
    assert result.payload["coverage"]["skipped"] == 1


def test_unconfigured_everywhere(tmp_path):
    project(tmp_path, """
services: {worker: {}}
dependencies: [db]
resources: {disk: [{path: ., environments: [other]}]}
deploy: {command: do-deploy}
tasks: {build: {command: do-build, verify: health}}
""")
    ctx = make_ctx(tmp_path, "inspect", SafetyMode.read)
    assert inspect.run(ctx).payload["dependencies"][0]["status"] == "UNKNOWN"
    bundle = collect_evidence(ctx.manifest, "dev", FakeExecutor(), symptom="slow")
    assert bundle.dependencies[0]["status"] == "UNKNOWN"
    assert "all services healthy" not in render_report(bundle)
    plan = deploy.run(make_ctx(tmp_path, "deploy", SafetyMode.plan))
    assert plan.payload["plan"]["dependency_unknown"] == ["db"]
    for workflow, task in [(deploy, "deploy"), (run_task, "build")]:
        result = workflow.run(make_ctx(tmp_path, task, SafetyMode.apply))
        assert result.exit_code == 0
        assert result.payload["health"]["overall"] == "UNKNOWN"
        assert result.payload["health"]["collection"] == "unavailable"
        assert "UNKNOWN" in result.human_text() and "verified UNKNOWN" not in result.human_text()


def test_strict_cli_and_private_probe_data(tmp_path, capsys):
    project(tmp_path, """
services: {worker: {health: {type: command, command: 'echo private-value'}}}
dependencies: [db]
resources: {disk: [{path: ., environments: [other]}]}
""")
    args = ["health", "--project-dir", str(tmp_path), "--strict"]
    assert main(args + ["--json"]) == 1
    doc = json.loads(capsys.readouterr().out)
    assert not doc["ok"] and doc["data"]["overall"] == "UNKNOWN"
    assert main(args) == 1
    text = capsys.readouterr().out
    assert "UNKNOWN" in text and "1/2" in text and "db" in text
    run = Path(doc["run"])
    assert "private-value" not in text + str(doc) + (run / "evidence/health.json").read_text()
    assert "private-value" not in (run / "commands.log").read_text()


@pytest.mark.parametrize("line", [
    "services: {web: {required: 1}}", "dependencies: [{name: db, required: 'no'}]",
    "services: {web: {health: {type: http, url: 'file:///tmp/example'}}}",
    "services: {web: {health: {type: port, port: '80; echo bad'}}}",
    "services: {web: {health: {type: command, command: ' '}}}",
    "dependencies: [{name: db, check: ' '}]",
])
def test_invalid_probe_options(tmp_path, line):
    with pytest.raises(ManifestError):
        load_manifest(project(tmp_path, line))


def test_strict_logs_and_optional_service(tmp_path, healthy_disk):
    project(tmp_path, """
services:
  api: {health: {type: command, command: ready}, logs: {paths: [app.log]}}
  worker: {required: false, health: {type: command, command: stopped}}
""")
    for log, expected in [("", 0), ("ERROR", 1)]:
        ex = FakeExecutor({**healthy_disk, "stopped": 1, "tail -n 50 app.log": (0, log)})
        result = verify.run(make_ctx(tmp_path, "verify", SafetyMode.read, ex, strict=True))
        assert result.exit_code == expected and result.payload["status"] == "DEGRADED"
        assert result.payload["health"]["services"][1]["status"] == "FAILED"
        assert result.payload["required_ready"] is (expected == 0)


def test_remote_locations_and_empty_scope(tmp_project, healthy_disk, healthy_http):
    m = load_manifest(tmp_project)
    remote = FakeExecutor({**healthy_http, **healthy_disk})
    role = FakeExecutor()
    data = check_health(m, "prod", remote,
                        service_executor=lambda s: role if s.host else remote).to_dict()
    assert data["services"][1]["checks"][0]["location"] == "ssh:compute"
    assert data["resources"]["disk_paths"][0]["location"] == "ssh:primary"
    assert "prod-host" not in str(data) and "/dev/sda" not in str(data)
    assert data["services"][0]["checks"][0]["evidence"] == "http_status"
    project(tmp_project, """
services: {absent: {environments: [other]}}
dependencies: [{name: absent, environments: [other]}]
resources: {disk: [{path: ., environments: [other]}]}
""")
    report = check_health(load_manifest(tmp_project), "dev", remote)
    assert report.collection == "unavailable" and report.overall == "UNKNOWN"
    assert report.coverage["skipped"] == 3 and report.coverage["percent"] is None


@pytest.mark.parametrize("response", ["-5%", "120%"])
def test_impossible_disk_usage_is_unknown(tmp_path, response):
    project(tmp_path, "resources: {disk: [{path: .}]}")
    ex = FakeExecutor(policy=lambda _: (0, "Filesystem Use%\ndisk " + response))
    assert check_health(load_manifest(tmp_path), "dev", ex).overall == "UNKNOWN"


def test_saved_summary_matches_terminal_without_private_run_path(tmp_path, healthy_disk):
    project(tmp_path, """
services: {backup: {}, scheduler: {}}
dependencies: [{name: db, check: probe-db}]
""")
    ctx = make_ctx(tmp_path, "health", SafetyMode.read, FakeExecutor({**healthy_disk, "probe-db": 1}))
    result = health.run(ctx)
    text = (ctx.recorder.run_dir / "evidence/health.txt").read_text(encoding="utf-8")
    assert str(tmp_path) not in text
    assert text.strip() == result.human_text().split("  run record:")[0].strip()
    assert "2/4" in text and "DEGRADED" in text and "local" in text
    assert text.index("Next for dependency db") < text.index("Next for backup")
    assert text.count("Add a read-only check") == 1


def test_required_service_ssh_error_does_not_suggest_rollback(tmp_project, healthy_http):
    class Disconnected(FakeExecutor):
        def run(self, command, **kwargs):
            result = super().run(command, **kwargs)
            if "8000" in command:
                result.status, result.exit_code = ExecStatus.error, 255
            return result

    ctx = make_ctx(tmp_project, "deploy", SafetyMode.apply, Disconnected(healthy_http))
    result = deploy.run(ctx)
    assert result.exit_code == 1 and result.payload["deploy"]["executed"]
    assert result.payload["health"]["overall"] == "UNKNOWN"
    assert "rollback" not in ctx.recorder.resolution


def test_strict_verify_explains_failed_gate(tmp_path, capsys):
    project(tmp_path, """
services: {api: {health: {type: command, command: 'echo ok'}, logs: {paths: [absent.log]}}}
resources: {disk: [{path: ., environments: [other]}]}
""")
    assert main(["verify", "--strict", "--project-dir", str(tmp_path)]) == 1
    text = capsys.readouterr().out
    assert "Required checks" in text and "log unavailable" in text


@pytest.mark.parametrize("exit_code,reason", [(28, "timeout"), (63, "response_too_large")])
def test_http_transfer_failure_cannot_pass_on_partial_body(tmp_path, exit_code, reason):
    project(tmp_path, """
services:
  api: {health: {type: http, url: 'http://localhost/', contains: ready}}
""")
    report = check_health(load_manifest(tmp_path), "dev",
                          FakeExecutor(policy=lambda _: (exit_code, "ready\n200")))
    check = report.service("api").checks[0]
    assert check.status == "UNKNOWN" and check.reason == reason
    assert not check.collected and report.default_failure


def test_invalid_probe_manifest_does_not_crash(tmp_path):
    with pytest.raises(ManifestError):
        load_manifest(project(tmp_path, "services: {web: {health: {type: [http]}}}"))


def test_optional_success_cannot_certify_project(tmp_path, healthy_disk):
    project(tmp_path, """
services:
  extra: {required: false, health: {type: command, command: check-extra}}
  api: {environments: [other]}
""")
    for strict in (False, True):
        ctx = make_ctx(tmp_path, "health", SafetyMode.read, FakeExecutor(healthy_disk), strict=strict)
        result = health.run(ctx)
        assert result.payload["overall"] == "UNKNOWN"
        assert result.payload["collection"] == "complete"
        assert result.payload["coverage"]["percent"] == 100
        assert not result.payload["required_ready"]
        assert result.exit_code == int(strict)


@pytest.mark.parametrize("mode", ["plan", "apply"])
@pytest.mark.parametrize("workflow", ["verify", "diagnose"])
def test_read_workflow_never_elevates_log_command(tmp_path, capsys, workflow, mode):
    project(tmp_path, """
services:
  api: {health: {type: command, command: 'echo ok'}, logs: {command: 'printf harmless'}}
resources: {disk: [{path: ., environments: [other]}]}
""")
    args = [workflow, "--mode", mode, "--project-dir", str(tmp_path), "--json"]
    rc = main(args + (["--strict"] if workflow == "verify" else []))
    doc = json.loads(capsys.readouterr().out)
    data = doc["data"]
    if workflow == "verify":
        assert rc == 1 and not data["required_ready"]
        assert not data["log_findings"][0]["available"]
    else:
        assert not data["services"][0]["logs"][0]["available"]
    assert "mode: read" in (Path(doc["run"]) / "run.yaml").read_text()


def test_failed_deploy_log_collection_stays_read_only(tmp_path):
    from compoundops.executor.guarded import GuardedExecutor

    project(tmp_path, "services: {api: {logs: {command: 'printf harmless'}}}")
    inner = FakeExecutor()
    ctx = make_ctx(tmp_path, "deploy", SafetyMode.apply, GuardedExecutor(inner, SafetyMode.apply))
    names = deploy._collect_service_logs(ctx)
    assert not inner.calls
    text = (ctx.recorder.run_dir / "evidence" / names[0]).read_text()
    assert "blocked" in text and "printf harmless" not in text


def test_private_log_arguments_and_run_metadata(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("TEST_PRIVATE", "synthetic-private-value")
    project(tmp_path, """
secrets: [TEST_PRIVATE]
services: {api: {logs: {command: 'test -n private-argument'}}}
""")
    main(["diagnose", "--project-dir", str(tmp_path), "--json",
          "--actor", "synthetic-private-value", "--symptom", "synthetic-private-value"])
    stdout = capsys.readouterr().out
    doc = json.loads(stdout)
    assert doc["data"]["services"][0]["logs"][0]["available"]
    for artifact in Path(doc["run"]).rglob("*"):
        if artifact.is_file():
            text = artifact.read_text(encoding="utf-8")
            assert "synthetic-private-value" not in text, artifact.name
            assert "private-argument" not in text, artifact.name
    assert "synthetic-private-value" not in stdout and "private-argument" not in stdout


def test_redaction_does_not_hide_status_for_auth_service(tmp_path, healthy_disk):
    project(tmp_path, "services: {auth: {health: {type: command, command: check-auth}}}")
    ctx = make_ctx(tmp_path, "health", SafetyMode.read, FakeExecutor({**healthy_disk, "check-auth": 1}))
    result = health.run(ctx)
    row = next(line for line in result.human_text().splitlines() if "auth" in line)
    assert "FAILED" in row and "REDACTED" not in row


@pytest.mark.parametrize("url", ["http://user:private@localhost/", "http://localhost:bogus/",
                                 "https://[bad/", "http://?private"])
def test_reject_unsafe_http_target_without_echo(tmp_path, url):
    project(tmp_path, f"services: {{api: {{health: {{type: http, url: '{url}'}}}}}}")
    with pytest.raises(ManifestError) as exc:
        load_manifest(tmp_path)
    assert url not in str(exc.value)


def test_blank_log_command_is_not_a_clean_log_scan(tmp_path):
    project(tmp_path, "services: {api: {logs: {command: '   '}}}")
    with pytest.raises(ManifestError):
        load_manifest(tmp_path)


def test_ssh_environment_requires_portable_variable_names(tmp_path):
    project(tmp_path, "")
    (tmp_path / ".ops/project-ops.yaml").write_text(
        "project: {name: sample}\nenvironments: {dev: {type: ssh, host: example.invalid, "
        "env: {'bad key': example}}}")
    with pytest.raises(ManifestError, match="env"):
        load_manifest(tmp_path)


def test_posix_probe_arguments_are_operands(tmp_path):
    from compoundops.health.checker import health_command
    from compoundops.health.probes import disk_command, log_tail

    project(tmp_path, "services: {api: {health: {type: process, pattern: '-worker'}}}")
    assert health_command(load_manifest(tmp_path).services["api"]).endswith("-- -worker")
    assert disk_command("-data", "posix").endswith(" ./-data")
    assert log_tail("-log", "posix").endswith(" ./-log")


@pytest.mark.parametrize("line", [
    "services: {'../fake': {}}",
    r"services: {'..\fake': {}}",
    "services: {on: {}}",
    "diagnose: {facts: [{name: '../fake', command: 'echo example'}]}",
    "services: {api: {logs: {paths: [null]}}}",
    "resources: {disk: [{path: '   '}]}",
])
def test_invalid_evidence_labels_or_paths_fail_validation(tmp_path, line):
    with pytest.raises(ManifestError):
        load_manifest(project(tmp_path, line))


def test_unreachable_threshold_never_green(tmp_path, healthy_disk):
    project(tmp_path, "resources: {disk: [{path: ., warn_percent: 101}]}")
    report = check_health(load_manifest(tmp_path), "dev", FakeExecutor(healthy_disk))
    assert report.collection == "complete"
    assert report.overall == "UNKNOWN" and not report.required_ready
    assert report.disks[0].check.reason == "invalid_threshold"


def test_short_secret_does_not_corrupt_status_enums(tmp_path, healthy_disk):
    project(tmp_path, "services: {api: {health: {type: command, command: check}}}")
    ctx = make_ctx(tmp_path, "health", SafetyMode.read, FakeExecutor(healthy_disk))
    ctx.recorder.secret_values = ["EA", "ASS"]
    data = health.run(ctx).payload
    assert data["overall"] == "READY"
    assert data["services"][0]["checks"][0]["status"] == "PASS"
    assert json.loads((ctx.recorder.run_dir / "evidence/health.json").read_text()) == data


def test_quoted_secret_redacted_as_one_value():
    from compoundops.run.redactor import redact
    assert "second" not in redact('ERROR "password": "first second"')


def test_default_http_budget_includes_remote_setup(tmp_path):
    project(tmp_path, "services: {api: {health: {type: http, url: 'http://localhost/'}}}")

    class SlowSetup(FakeExecutor):
        def run(self, command, **kwargs):
            if command.startswith("curl "):
                assert kwargs["timeout"] == 60
            return super().run(command, **kwargs)

    check_health(load_manifest(tmp_path), "dev", SlowSetup())


def test_posix_process_cannot_match_its_probe_shell_or_evade_existing_deny(tmp_path):
    from compoundops.executor.guarded import GuardedExecutor
    from compoundops.health.checker import health_command

    project(tmp_path, "services: {api: {health: {type: process, pattern: example_worker}}}")
    service = load_manifest(tmp_path).services["api"]
    cmd = health_command(service)
    assert cmd == "exec pgrep -f example_worker"
    ex = FakeExecutor()
    guard = GuardedExecutor(ex, SafetyMode.read, trusted_commands={cmd}, deny_patterns=["pgrep *"])
    assert not guard.run(cmd).ok
    assert not ex.calls


def test_denied_log_argument_omitted_from_evidence(tmp_path, capsys):
    project(tmp_path, """
services: {api: {logs: {command: 'curl --data=private-argument'}}}
""")
    main(["verify", "--project-dir", str(tmp_path), "--json"])
    doc = json.loads(capsys.readouterr().out)
    assert doc["data"]["log_findings"][0]["available"] is False
    assert "private-argument" not in str(doc)


def test_multiline_secret_still_redacted():
    from compoundops.run.redactor import redact
    assert "private-value" not in redact("token:\n  private-value")
