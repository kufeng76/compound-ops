"""Collect health evidence via the same guarded executor locally and over SSH."""
from __future__ import annotations

import re
import shlex

from compoundops.executor.base import Executor
from compoundops.health.probes import disk_command, disk_percent, ps_literal
from compoundops.health.report import (
    CheckResult, DependencyHealth, DiskHealth, HealthReport, ServiceHealth,
)
from compoundops.models.execution import CommandResult, ExecStatus
from compoundops.models.manifest import (
    DependencySpec, DiskRule, EnvironmentSpec, HealthSpec, Manifest, ServiceSpec,
    service_scope, target_platform,
)


def parse_disk_percent(df_output: str) -> int | None:
    return disk_percent(df_output, "posix")


def location(env: EnvironmentSpec, role: str | None = None) -> str:
    if env.type == "local":
        return "local"
    return f"ssh:{role}" if role and role in env.hosts else "ssh:primary"


def _unavailable(name: str, result: CommandResult) -> CheckResult | None:
    if result.transport_failed:
        return CheckResult("transport", "UNKNOWN", "SSH unavailable", "transport")
    if result.status is ExecStatus.timeout:
        return CheckResult(name, "UNKNOWN", "check timed out", "timeout")
    if result.exit_code in (127, 9009):
        return CheckResult(name, "UNKNOWN", "check command not found", "command_missing")
    if (result.status is ExecStatus.error or result.exit_code in (None, 126)
            or result.exit_code < 0):
        return CheckResult(name, "UNKNOWN", "could not run check", "execution_error")
    return None


def _command_check(name: str, result: CommandResult) -> CheckResult:
    error = _unavailable(name, result)
    if error:
        return error
    if result.ok:
        return CheckResult(name, "PASS", "check passed (exit=0)", "passed", evidence="command_exit")
    return CheckResult(name, "FAIL", f"check failed (exit={result.exit_code})", "check_failed",
                       evidence="command_exit")


def check_dependency(dep: DependencySpec, executor: Executor, target: str) -> CheckResult:
    if dep.check:
        check = _command_check(dep.name, executor.run(dep.check, timeout=30))
    else:
        check = CheckResult(dep.name, "UNKNOWN", "no check configured", "not_configured")
    check.location, check.required = target, dep.required
    return check


def dependency_summary(dep: DependencySpec, executor: Executor, target: str) -> dict:
    check = check_dependency(dep, executor, target)
    return {**check.to_dict(), "name": dep.name, "transport_failed": check.reason == "transport"}


def _disk(rule: DiskRule, env: EnvironmentSpec, executor: Executor) -> DiskHealth:
    platform = target_platform(env)
    percent = None
    if rule.environments is not None and env.name not in rule.environments:
        check = CheckResult("disk", "SKIPPED", "outside this environment", "out_of_scope")
    else:
        result = executor.run(disk_command(rule.path, platform), timeout=30)
        percent = disk_percent(result.stdout, platform) if result.ok else None
        if percent is None:
            error = _unavailable("disk", result)
            check = CheckResult("disk", "UNKNOWN", f"disk usage unavailable on {rule.path}",
                                error.reason if error else "disk_unavailable")
        elif not 1 <= rule.warn_percent <= 100:
            check = CheckResult("disk", "UNKNOWN", f"invalid warning threshold on {rule.path}",
                                "invalid_threshold")
        elif percent >= rule.warn_percent:
            check = CheckResult("disk", "WARN", f"disk usage {percent}% on {rule.path} "
                                f"(threshold {rule.warn_percent}%)", "disk_threshold")
        else:
            check = CheckResult("disk", "PASS", f"{percent}% used (below {rule.warn_percent}%)", "passed")
    if percent is not None:
        check.evidence = "disk_usage"
    check.location = location(env)
    return DiskHealth(rule.path, percent, rule.warn_percent, check)


def check_health(manifest: Manifest, env_name: str, executor: Executor, *,
                 service_executor=None) -> HealthReport:
    env = manifest.environments[env_name]
    services = []
    for svc in manifest.services.values():
        reason = service_scope(svc, env)
        if reason is not None:
            check = CheckResult("scope", "SKIPPED", reason, "out_of_scope", required=svc.required)
            check.location = location(env, svc.host)
            services.append(ServiceHealth(svc.name, [check], svc.host or ""))
            continue
        routed = service_executor(svc) if service_executor else executor
        role = svc.host if routed is not executor else None
        services.append(check_service(svc, routed, platform=target_platform(env, svc.host),
                                      target=location(env, role)))

    dependencies = []
    for dep in manifest.dependencies:
        if dep.environments is not None and env_name not in dep.environments:
            check = CheckResult(dep.name, "SKIPPED", "outside this environment", "out_of_scope",
                                location(env), dep.required)
        else:
            check = check_dependency(dep, executor, location(env))
        dependencies.append(DependencyHealth(dep.name, check))

    rules = manifest.resources.disk if manifest.resources else []
    disks = [_disk(rule, env, executor) for rule in rules or [DiskRule(path=".")]]
    return HealthReport(services, dependencies, disks, default_disk=not rules)


def _http_command(health: HealthSpec, platform: str) -> str:
    timeout = health.timeout or 5
    if platform == "windows":
        body = ""
        if health.contains:
            body = (
                "$stream = $res.GetResponseStream(); $bytes = [byte[]]::new(65537); $n = 0; "
                "while ($n -lt $bytes.Length) { $r = $stream.Read($bytes,$n,$bytes.Length-$n); "
                "if (!$r) { break }; $n += $r }; if ($n -gt 65536) { exit 63 }; "
                "[Console]::Out.WriteLine([Text.Encoding]::UTF8.GetString($bytes,0,$n)); "
            )
        return (
            f"$req = [Net.HttpWebRequest]::Create({ps_literal(health.url)}); "
            f"$req.Timeout = {timeout * 1000}; $req.ReadWriteTimeout = {timeout * 1000}; "
            "$req.AllowAutoRedirect = $false; "
            "try { $res = $req.GetResponse() } catch [Net.WebException] { "
            "if ($_.Exception.Status -eq 'Timeout') { exit 28 }; "
            "if ($_.Exception.Status -eq 'ConnectFailure') { exit 7 }; "
            "$res = $_.Exception.Response; if (!$res) { exit 2 } }; "
            f"try {{ {body}[int]$res.StatusCode }} finally {{ $res.Close() }}"
        )
    # Disable user curlrc, globbing and option parsing for manifest data.
    output = r"--max-filesize 65536 -w '\n%{http_code}'" if health.contains else "-o /dev/null -w '%{http_code}'"
    return f"curl -q -g -sS {output} --max-time {timeout} -- {shlex.quote(health.url)}"


def health_command(service: ServiceSpec, *, platform: str = "posix") -> str | None:
    health = service.health
    if health is None:
        return None
    if health.type == "http":
        return _http_command(health, platform)
    if health.type == "process":
        pattern = health.pattern or service.name
        if platform == "windows":
            return ("try { $found = Get-CimInstance Win32_Process | Where-Object { "
                    f"$_.ProcessId -ne $PID -and $_.CommandLine -match {ps_literal(pattern)} }}; "
                    "} catch { exit 2 }; if (!$found) { exit 1 }")
        separator = "-- " if pattern.startswith("-") else ""
        # Replace sh -c so its own argument list cannot satisfy the pattern.
        return f"exec pgrep -f {separator}{shlex.quote(pattern)}"
    if health.type == "port":
        if platform == "windows":
            return ("$tcp = [Net.Sockets.TcpClient]::new(); try { "
                    f"$tcp.Connect('127.0.0.1', [int]{ps_literal(str(health.port))}) "
                    "} finally { $tcp.Dispose() }")
        return f"nc -z 127.0.0.1 {health.port}"
    return health.command


def _http_check(health: HealthSpec, result: CommandResult) -> CheckResult:
    if not result.ok:
        if result.exit_code == 28:
            return CheckResult("http", "UNKNOWN", "HTTP check timed out", "timeout")
        if result.exit_code == 63 and health.contains:
            return CheckResult("http", "UNKNOWN", "response exceeds 64 KiB", "response_too_large")
        if result.exit_code == 7:
            return CheckResult("http", "FAIL", "could not connect to endpoint", "check_failed",
                               evidence="connection")
        return CheckResult("http", "UNKNOWN", f"HTTP probe failed (exit={result.exit_code})",
                           "execution_error")
    body, separator, code = result.stdout.rstrip("\r\n").rpartition("\n")
    if health.contains and len(body.encode()) > 65536:
        return CheckResult("http", "UNKNOWN", "response exceeds 64 KiB", "response_too_large")
    if not re.fullmatch("[1-5][0-9]{2}", code) or bool(health.contains) != bool(separator):
        return CheckResult("http", "UNKNOWN", "invalid HTTP probe output", "invalid_response")
    number = int(code)
    if health.expected_status is None and 300 <= number < 400:
        status, reason, detail = "UNKNOWN", "redirect", "response received, readiness unconfirmed"
    elif number not in (health.expected_status or range(200, 300)):
        status, reason, detail = "FAIL", "unexpected_status", "unexpected status"
    elif health.contains and health.contains not in body:
        status, reason, detail = "FAIL", "content_mismatch", "expected content missing"
    else:
        status, reason = "PASS", "passed"
        detail = "expected content found" if health.contains else "responded with the expected status only"
    matched_body = health.contains and reason in ("passed", "content_mismatch")
    return CheckResult("http", status, f"HTTP {code} — {detail}", reason, http_status=number,
                       evidence="http_content" if matched_body else "http_status")


def check_service(service: ServiceSpec, executor: Executor, *, platform: str = "posix",
                  target: str = "local") -> ServiceHealth:
    health = service.health
    cmd = health_command(service, platform=platform)
    if not health or not cmd:
        check = CheckResult("health", "UNKNOWN", "no health check configured", "not_configured")
    else:
        # Preserve the original outer budget for SSH and PowerShell startup.
        timeout = health.timeout or 60
        if health.type == "http" and health.timeout is not None:
            timeout += 5
        result = executor.run(cmd, timeout=timeout)
        if health.type == "http":
            check = _unavailable("http", result) or _http_check(health, result)
        else:
            check = _command_check(health.type, result)
            if health.type in ("process", "port") and check.collected:
                if result.exit_code not in (0, 1):
                    check = CheckResult(health.type, "UNKNOWN", "probe error", "execution_error")
                elif health.type == "process":
                    check.evidence = "process"
                    check.detail = "process found" if result.ok else "process not found"
                else:
                    check.evidence = "port"
                    check.detail = "port open" if result.ok else "could not connect to port"
    check.location, check.required = target, service.required
    return ServiceHealth(service.name, [check], service.host or "")


def memory_probes(os_fact: str) -> tuple[str, str | None]:
    """Memory fact probes chosen by the os fact: Linux hosts
    never run macOS-only vm_stat, Darwin hosts never run free; unknown or
    unavailable keeps the legacy try-both order."""
    if "Darwin" in os_fact:
        return ("vm_stat", None)
    if "Linux" in os_fact:
        return ("free -m", None)
    return ("free -m", "vm_stat")
