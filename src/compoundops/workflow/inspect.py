"""inspect workflow: collect environment facts, dependencies, service state."""

from __future__ import annotations

import json

from compoundops.health.checker import check_service, memory_probes, parse_disk_percent
from compoundops.models.manifest import service_scope
from compoundops.models.run import RunStatus, RunStep
from compoundops.safety.policy import check_workflow
from compoundops.workflow.base import WorkflowContext, WorkflowResult

def _fact(executor, primary: str, fallback: str | None = None) -> str:
    """Run a fact probe without shell operators (READ-mode safe), with an
    in-Python fallback for platforms lacking the primary program."""
    for cmd in (primary, fallback):
        if cmd is None:
            continue
        result = executor.run(cmd, timeout=30)
        if result.ok:
            return result.stdout.strip() or result.stderr.strip() or "(unavailable)"
    return "(unavailable)"


_FACTS = {
    "os": ("uname -a", None),
    "disk": ("df -h .", None),
    "runtime": ("python3 --version", "python --version"),
}


def run(ctx: WorkflowContext) -> WorkflowResult:
    ok, reason = check_workflow("inspect", ctx.mode)
    if not ok:
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": reason}, [reason])

    facts = {name: _fact(ctx.executor, primary, fallback)
             for name, (primary, fallback) in _FACTS.items()}
    # os-aware memory probe: Linux never runs macOS-only vm_stat
    facts["memory"] = _fact(ctx.executor, *memory_probes(facts.get("os", "")))
    ctx.recorder.add_step(RunStep("facts", "successful", "os/disk/memory/runtime collected"))
    disk_percent = parse_disk_percent(facts["disk"])

    dependencies = []
    for dep in ctx.manifest.dependencies:
        if dep.check:
            result = ctx.executor.run(dep.check, timeout=30)
            dependencies.append({
                "name": dep.name,
                "status": "PASS" if result.ok else "FAIL",
                "detail": f"exit={result.exit_code}",
            })
        else:
            dependencies.append(
                {"name": dep.name, "status": "PASS", "detail": "declared without check"}
            )
    ctx.recorder.add_step(RunStep("dependencies", "successful",
                                  f"{len(dependencies)} checked"))

    services = []
    for service in ctx.manifest.services.values():
        reason = service_scope(service, ctx.env)
        if reason is not None:
            # out of scope for this environment: visible entry
            services.append({"name": service.name, "status": "SKIPPED",
                             "host": service.host or "",
                             "checks": [{"name": "scope", "status": "PASS",
                                         "detail": reason, "command": None}]})
            continue
        health = check_service(service, ctx.executor)
        services.append(health.to_dict())
    ctx.recorder.add_step(RunStep("services", "successful",
                                  f"{len(services)} probed"))

    payload = {
        "facts": facts,
        "disk_percent": disk_percent,
        "dependencies": dependencies,
        "services": services,
    }
    ctx.recorder.add_evidence("inspect.json", json.dumps(payload, indent=2))
    ctx.recorder.finish(RunStatus.successful)
    human = [f"inspect {ctx.manifest.project.name}/{ctx.env_name}",
             f"  os: {facts['os'].splitlines()[0] if facts['os'] else '?'}"]
    failed_deps = [d for d in dependencies if d["status"] == "FAIL"]
    if failed_deps:
        human.append(f"  ! dependencies failing: {', '.join(d['name'] for d in failed_deps)}")
    failed_services = [s for s in services if s["status"] == "FAILED"]
    if failed_services:
        human.append(f"  ! services failing: {', '.join(s['name'] for s in failed_services)}")
    human.append(f"  run record: {ctx.recorder.run_dir}")
    return WorkflowResult(RunStatus.successful, 0, payload, human)
