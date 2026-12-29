"""Read-only health report, with an opt-in required-check gate."""
from __future__ import annotations

from compoundops.health.checker import check_health
from compoundops.health.report import HealthReport
from compoundops.models.run import RunStatus, RunStep
from compoundops.run.redactor import redact
from compoundops.safety.policy import check_workflow
from compoundops.workflow.base import WorkflowContext, WorkflowResult


def summary(report: HealthReport, *, strict_result: bool | None = None) -> list[str]:
    rows = [(s.name + (f" [{s.host}]" if s.host else ""), s.status, s.checks[0])
            for s in report.services]
    rows.extend((f"dependency {d.name}", d.check.status, d.check) for d in report.dependencies)
    rows.extend((f"disk {d.path}", d.check.status, d.check) for d in report.disks)
    lines = []
    for name, status, check in rows:
        optional = "" if check.required else ", optional"
        target = check.location
        if check.evidence == "disk_usage" and target == "local":
            target = "local machine only"
        # A service named "auth" or "token" looks like a credential assignment.
        if redact(f"{name}: {status}") != f"{redact(name)}: {status}":
            name += " [check]"
        lines.append(f"  {name}: {status} — {check.detail} ({target}{optional})")
    c = report.coverage
    lines.append(f"  Verified {c['verified']}/{c['expected']} checks, {c['passed']} passed, "
                 f"{c['abnormal']} abnormal, {c['unknown']} unknown, {c['skipped']} skipped.")
    if strict_result is not None:
        lines.append("  Required checks passed." if strict_result else
                     "  Required checks did not all pass. Review before proceeding.")
    if not report.has_project_check():
        lines.append("  No project checks in scope. Configure a service or dependency check.")
    elif not report.has_project_check(required_only=True):
        lines.append("  No required project checks in scope. Select a required check before using strict mode.")
    for statuses in (("FAIL", "WARN"), ("UNKNOWN",)):
        actions = {}
        for name, _, check in rows:
            if check.status in statuses:
                actions.setdefault(check.next_step, []).append(name)
        for action, names in actions.items():
            lines.append(f"  Next for {', '.join(names)} — {action}")
    return lines


def run(ctx: WorkflowContext) -> WorkflowResult:
    ok, reason = check_workflow("health", ctx.mode)
    if not ok:
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": reason}, [reason])

    report = check_health(ctx.manifest, ctx.env_name, ctx.executor,
                          service_executor=ctx.executor_for)
    failed = not report.required_ready if ctx.options.get("strict") else report.default_failure
    run_status = RunStatus.failed if failed else RunStatus.successful
    ctx.recorder.add_step(RunStep(
        "health", run_status.value,
        f"overall={report.overall} collection={report.collection} required_ready={report.required_ready}",
    ))
    data = report.to_dict()
    ctx.recorder.add_json_evidence("health.json", data)
    human = [f"health {ctx.manifest.project.name}/{ctx.env_name}: {report.overall}",
             *summary(report, strict_result=report.required_ready if ctx.options.get("strict") else None)]
    ctx.recorder.add_evidence("health.txt", "\n".join(human) + "\n")
    ctx.recorder.finish(
        run_status,
        problems=[f"health status {report.overall}"] if report.overall != "READY" or failed else [],
        resolution=f"health status: {report.overall}",
    )
    human.append(f"  run record: {ctx.recorder.run_dir}")
    return WorkflowResult(run_status, int(failed), ctx.recorder.redact_data(data),
                          ctx.recorder.redact_data(human))
