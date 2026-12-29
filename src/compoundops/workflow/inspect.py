"""inspect workflow: collect environment facts, dependencies, service state."""

from __future__ import annotations

from compoundops.health.checker import check_service, dependency_summary, location, memory_probes
from compoundops.health.probes import disk_percent, fact_commands
from compoundops.models.manifest import service_scope, target_platform
from compoundops.models.run import RunStatus, RunStep
from compoundops.safety.policy import check_workflow
from compoundops.workflow.base import WorkflowContext, WorkflowResult


def _fact(executor, primary: str, fallback: str | None, errors: list[str]) -> str:
    """Run a fact probe without shell operators (READ-mode safe), with an
    in-Python fallback for platforms lacking the primary program."""
    for cmd in (primary, fallback):
        if cmd is None:
            continue
        result = executor.run(cmd, timeout=30)
        if result.ok:
            return result.stdout.strip() or result.stderr.strip() or "(unavailable)"
        if result.stderr.strip():
            errors.append(result.stderr.strip())
    return "(unavailable)"


def run(ctx: WorkflowContext) -> WorkflowResult:
    ok, reason = check_workflow("inspect", ctx.mode)
    if not ok:
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": reason}, [reason])

    platform = target_platform(ctx.env)
    errors: list[str] = []
    facts = {name: _fact(ctx.executor, primary, fallback, errors)
             for name, (primary, fallback) in fact_commands(platform).items()}
    # os-aware memory probe: Linux never runs macOS-only vm_stat
    if "memory" not in facts:
        facts["memory"] = _fact(ctx.executor, *memory_probes(facts.get("os", "")), errors)
    failed = all(facts[name] == "(unavailable)" for name in ("os", "disk", "memory"))
    status = RunStatus.failed if failed else RunStatus.successful
    detail = "environment facts collected"
    if failed:
        detail = "OS, disk and memory unavailable"
        if errors:
            detail += " — " + ctx.recorder.redact(errors[0]).splitlines()[0][:240]
    ctx.recorder.add_step(RunStep("facts", status.value, detail))
    percent = disk_percent(facts["disk"], platform)

    dependencies = [dependency_summary(dep, ctx.executor, location(ctx.env))
                    for dep in ctx.manifest.dependencies_for(ctx.env_name)]
    ctx.recorder.add_step(RunStep("dependencies", "successful",
                                  f"{len(dependencies)} in scope"))

    services = []
    for service in ctx.manifest.services.values():
        reason = service_scope(service, ctx.env)
        if reason is not None:
            # out of scope for this environment: visible entry
            services.append({"name": service.name, "status": "SKIPPED",
                             "host": service.host or "",
                             "checks": [{"name": "scope", "status": "SKIPPED",
                                         "detail": reason, "command": None}]})
            continue
        routed = ctx.executor_for(service)
        health = check_service(service, routed,
                               platform=target_platform(ctx.env, service.host),
                               target=location(ctx.env, service.host if routed is not ctx.executor else None))
        services.append(health.to_dict())
    ctx.recorder.add_step(RunStep("services", "successful",
                                  f"{len(services)} listed"))

    payload = {
        "facts": facts,
        "disk_percent": percent,
        "dependencies": dependencies,
        "services": services,
    }
    if failed:
        payload["error"] = detail
    ctx.recorder.add_json_evidence("inspect.json", payload)
    ctx.recorder.finish(status, problems=[detail] if failed else [])
    human = [f"inspect {ctx.manifest.project.name}/{ctx.env_name}",
             f"  os: {facts['os'].splitlines()[0] if facts['os'] else '?'}"]
    if failed:
        human.append(f"  ! {detail}")
    failed_deps = [d for d in dependencies if d["status"] == "FAIL"]
    if failed_deps:
        human.append(f"  ! dependencies failing: {', '.join(d['name'] for d in failed_deps)}")
    failed_services = [s for s in services if s["status"] == "FAILED"]
    if failed_services:
        human.append(f"  ! services failing: {', '.join(s['name'] for s in failed_services)}")
    for item in dependencies + services:
        if item["status"] == "UNKNOWN":
            human.append(f"  ? {item['name']}: UNKNOWN")
    human.append(f"  run record: {ctx.recorder.run_dir}")
    return WorkflowResult(status, 1 if failed else 0, ctx.recorder.redact_data(payload),
                          ctx.recorder.redact_data(human))
