"""deploy workflow: Recall -> Inspect -> Preflight -> Plan -> Approval ->
Execute -> Verify -> Run Record (docs/architecture.md section 7).

The recall and preflight steps implement the experience loop's core promise:
past incidents surface as known risks here, their machine-runnable
preflight_checks run before anything changes, and a failing check from a
high-severity verified experience blocks APPLY unless --accept-risks.
"""

from __future__ import annotations

from compoundops.executor.guarded import GuardedExecutor
from compoundops.models.experience import Experience
from compoundops.health.checker import check_health, check_dependency, location
from compoundops.health.probes import log_tail
from compoundops.models.manifest import service_scope, target_platform
from compoundops.models.run import RunStatus, RunStep
from compoundops.safety.policy import SafetyMode, check_workflow
from compoundops.run.approvals import plan_digest
from compoundops.workflow.base import (
    WorkflowContext, WorkflowResult, full_evidence_text,
    gate_protected_apply, log_output, record_action_output,
)


def run(ctx: WorkflowContext) -> WorkflowResult:
    ok, reason = check_workflow("deploy", ctx.mode)
    if not ok:
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": reason}, [reason])

    action = ctx.manifest.deploy
    if action is None:
        msg = "no deploy command defined in manifest (deploy.command)"
        return WorkflowResult(RunStatus.error, 3, {"error": msg}, [msg])

    env = ctx.env

    # Recall: what do we already know about deploying this project?
    verified, known_risks, candidate_exps = _recall(ctx)
    verified_ids = [exp.id for exp in verified]
    recalled_ids = verified_ids + [c["id"] for c in candidate_exps]
    ctx.recorder.add_step(RunStep(
        "recall", "successful",
        f"{len(verified_ids)} verified, {len(candidate_exps)} candidate(s) recalled"
        + (f": {', '.join(recalled_ids)}" if recalled_ids else ""),
    ))

    # Advisory only. Do not describe missing probes as reachable.
    deps = ctx.manifest.dependencies_for(ctx.env_name)
    dep_checks = [(dep.name, check_dependency(dep, ctx.executor, location(ctx.env))) for dep in deps]
    dep_failures = [f"{name} ({c.detail})" for name, c in dep_checks if c.status == "FAIL"]
    dep_unknown = [name for name, c in dep_checks if c.status == "UNKNOWN"]
    ctx.recorder.add_step(RunStep(
        "inspect", "successful" if not dep_failures else "failed",
        f"{len(dep_checks)} dependencies, {len(dep_failures)} failed, {len(dep_unknown)} unknown",
    ))

    # Preflight: run experience-derived checks (must exit 0)
    preflight, blocking = _preflight(ctx, verified)
    failing = [p for p in preflight if p["status"] == "FAIL"]
    ctx.recorder.add_step(RunStep(
        "preflight",
        "successful" if not failing else "failed",
        f"{len(preflight)} check(s) from recalled experience, "
        f"{len(failing)} failing, {len(blocking)} blocking",
    ))

    plan = {
        "environment": ctx.env_name,
        "protected": env.protected,
        "approval_digest": plan_digest(ctx.manifest.project.name,
                                       ctx.env_name, "deploy", action.command),
        "approval_required": env.protected,
        "commands": [{"step": "deploy", "command": action.command,
                      "timeout": action.timeout, "cwd": ctx.action_cwd}],
        "rollback": {"command": ctx.manifest.rollback.command}
        if ctx.manifest.rollback else None,
        "known_risks": known_risks,
        "candidate_experiences": candidate_exps,
        "dependency_failures": dep_failures,
        "dependency_unknown": dep_unknown,
        "verify": "health check after deploy (auto)",
    }

    if ctx.mode.value == "plan":
        ctx.recorder.add_step(RunStep("plan", "successful", "plan generated (plan-only run)"))
        ctx.recorder.add_json_evidence(
            "plan.json", {"plan": plan, "preflight": preflight})
        ctx.recorder.finish(RunStatus.successful, resolution="plan generated, nothing executed",
                            recalled=recalled_ids)
        human = [f"deploy plan for {ctx.manifest.project.name}/{ctx.env_name}:"]
        for entry in plan["commands"]:
            human.append(f"  $ {entry['command']}  (timeout {entry['timeout']}s)")
        human.append(f"  approval digest: {plan['approval_digest']}")
        if plan["rollback"]:
            human.append(f"  rollback: {plan['rollback']['command']}")
        for risk in known_risks:
            human.append(f"  known risk {risk['id']} [{risk['severity']}]: {risk['title']}")
        human.extend(_candidate_lines(candidate_exps))
        for entry in failing:
            human.append(f"  ! preflight FAIL {entry['experience']}: "
                         f"{entry['note'] or entry['check']}")
        if dep_failures:
            human.append(f"  ! dependency checks failed: {', '.join(dep_failures)}")
        if dep_unknown:
            human.append(f"  ? dependencies unknown: {', '.join(dep_unknown)}")
        human.append("  re-run with --mode apply to execute")
        human.append(f"  run record: {ctx.recorder.run_dir}")
        return WorkflowResult(RunStatus.successful, 0,
                              ctx.recorder.redact_data({"plan": plan, "preflight": preflight}),
                              ctx.recorder.redact_data(human))

    # APPLY path: blocking preflight failures require explicit acceptance
    if blocking and not ctx.options.get("accept_risks"):
        detail = "; ".join(
            f"{b['experience']}: {b['note'] or b['check']}" for b in blocking)
        msg = (f"blocked by failing high-severity preflight check(s) from "
               f"recalled experience — {detail}. Fix the underlying condition "
               f"or pass --accept-risks to proceed anyway")
        ctx.recorder.finish(RunStatus.blocked, problems=[msg],
                            resolution="fix condition or --accept-risks",
                            recalled=recalled_ids)
        return WorkflowResult(RunStatus.blocked, 2,
                              {"blocked": msg, "preflight": preflight}, [msg])

    # Approval chain for protected environments: --approve
    # plus a human's terminal-recorded approval of THIS plan digest
    approved, approval_msg, approval_entries = gate_protected_apply(
        ctx, task="deploy", command=action.command)
    if not approved:
        ctx.recorder.add_step(RunStep("approval", "blocked", approval_msg))
        ctx.recorder.finish(RunStatus.blocked, problems=[approval_msg],
                            resolution="relay the printed approve command to "
                                       "the human's terminal; single use",
                            recalled=recalled_ids)
        return WorkflowResult(RunStatus.blocked, 2,
                              {"blocked": approval_msg}, [approval_msg])
    for approval in approval_entries:
        ctx.recorder.record_approval(approval)
    if approval_entries:
        ctx.recorder.add_step(RunStep("approval", "successful",
                                      "ledger approval consumed: "
                                      + ", ".join(e["actor"]
                                                  for e in approval_entries)))

    # Artifact version: what is actually running on the target
    if ctx.manifest.project.version_command:
        vres = ctx.executor.run(ctx.manifest.project.version_command,
                                timeout=60, cwd=ctx.action_cwd)
        version_ev = ctx.recorder.add_evidence(
            "version.txt",
            vres.stdout + (f"\n--- stderr ---\n{vres.stderr}" if vres.stderr else "")
            or "(no output)")
        if vres.ok and vres.stdout.strip():
            artifact_version = vres.stdout.strip().splitlines()[0][:200]
            ctx.recorder.set_artifact_version(artifact_version)
            ctx.recorder.add_step(RunStep("version", "successful",
                                          f"artifact version: {artifact_version}",
                                          evidence=[version_ev.name]))
        else:
            ctx.recorder.add_step(RunStep("version", "failed",
                                          "version command failed or empty",
                                          evidence=[version_ev.name]))

    # Execute
    result = ctx.executor.run(action.command, timeout=action.timeout, cwd=ctx.action_cwd)
    output_evidence = record_action_output(ctx.recorder, "deploy", result)
    stdout_tail = next((ln.strip()[:120] for ln in reversed(result.stdout.splitlines())
                        if ln.strip()), "")
    stderr_lead = next((ln.strip()[:120] for ln in result.stderr.splitlines()
                        if ln.strip()), "")
    detail = f"exit={result.exit_code} duration={result.duration_s}s"
    if not result.ok and stderr_lead:
        detail += f" stderr: {stderr_lead}"
    ctx.recorder.add_step(RunStep("execute", result.status.value, detail,
                                  evidence=[output_evidence]))
    if not result.ok:
        problem = f"deploy command failed (exit={result.exit_code})"
        service_log_evidence = _collect_service_logs(ctx)
        resolution = (f"inspect evidence/{output_evidence} "
                      f"in run record {ctx.recorder.run_dir}")
        if ctx.manifest.rollback:
            resolution += (f"; if a version rollback is warranted: "
                           f"compoundops rollback --env {ctx.env_name}")
        ctx.recorder.finish(RunStatus.failed, problems=[problem],
                            resolution=resolution, recalled=recalled_ids)
        human = [problem, f"  output: {stdout_tail or stderr_lead or '(none)'}",
                 f"  evidence: {ctx.recorder.run_dir}/evidence/{output_evidence}"]
        human += [f"  service logs: evidence/{name}"
                  for name in service_log_evidence]
        human.append(f"  run record: {ctx.recorder.run_dir}")
        return WorkflowResult(RunStatus.failed, 1,
                              {"deploy": {"exit_code": result.exit_code, "executed": True},
                               "problems": [problem]},
                              human)

    # Verify
    report = check_health(ctx.manifest, ctx.env_name, ctx.executor,
                          service_executor=ctx.executor_for)
    ctx.recorder.add_step(RunStep("verify",
                                  "failed" if report.default_failure else "successful",
                                  f"health overall={report.overall}"))
    data = report.to_dict()
    ctx.recorder.add_json_evidence("post-deploy-health.json", data)
    if report.default_failure:
        problem = f"post-deploy verification {report.overall}"
        resolution = "inspect evidence/post-deploy-health.json"
        if ctx.manifest.rollback and report.overall == "FAILED":
            resolution += (f"; rollback if appropriate: "
                           f"compoundops rollback --env {ctx.env_name}")
        ctx.recorder.finish(RunStatus.failed, problems=[problem],
                            resolution=resolution, recalled=recalled_ids)
        return WorkflowResult(RunStatus.failed, 1,
                              {"deploy": {"executed": True}, "health": ctx.recorder.redact_data(data),
                               "problems": [problem]},
                              [problem, f"  run record: {ctx.recorder.run_dir}"])

    outcome = "verified READY" if report.overall == "READY" else f"health {report.overall}"
    problems = [f"pre-deploy dependency failures: {dep_failures}"] if dep_failures else []
    if report.overall != "READY":
        problems.append(outcome)
    ctx.recorder.finish(
        RunStatus.successful,
        problems=problems,
        resolution=f"deployed, {outcome}",
        recalled=recalled_ids,
    )
    human = [f"deploy {ctx.manifest.project.name}/{ctx.env_name}: executed, {outcome}"]
    if stdout_tail:
        human.append(f"  output: {stdout_tail}")
    for entry in failing:
        human.append(f"  ! risk accepted: preflight FAIL {entry['experience']}: "
                     f"{entry['note'] or entry['check']}")
    human.extend(_candidate_lines(candidate_exps))
    human.append(f"  run record: {ctx.recorder.run_dir}")
    return WorkflowResult(RunStatus.successful, 0,
                          {"deploy": {"executed": True}, "health": ctx.recorder.redact_data(data),
                           "preflight": preflight}, human)


def _candidate_lines(candidate_exps: list[dict]) -> list[str]:
    lines = [f"  ? unverified candidate {c['id']}: {c['title']}"
             for c in candidate_exps]
    if candidate_exps:
        lines.append("  review with: compoundops experience show <id> "
                     "(or run diagnose)")
    return lines


def _recall(ctx: WorkflowContext) -> tuple[list[Experience], list[dict], list[dict]]:
    """(verified_experiences, known_risks, candidate_entries) for a deploy.

    Candidates are display-only: surfaced in plan/human output and the run
    record, never run as preflight checks, never blocking — unreviewed
    machine-runnable code must not enter the APPLY path.
    """
    from compoundops.experience.recall import RecallQuery, recall
    from compoundops.experience.store import ExperienceStore

    store = ExperienceStore.load(ctx.manifest.root)
    query = RecallQuery(task="deploy", components=list(ctx.manifest.services),
                        environment=ctx.env_name)
    # The display ranking must not evict a trusted check. Keep the very objects
    # we ranked, so reusing an ID on disk cannot swap a command after recall.
    verified = [h.experience for h in recall(store, query)]
    candidates = [h.experience for h in recall(store, query, include_candidates=True)
                  if h.trust == "candidate"]
    risks = [{
        "id": exp.id,
        "title": exp.title,
        "severity": exp.severity,
        "prevention": exp.prevention,
        "source_run": exp.source_run,
        "path": str(exp.path) if exp.path else None,
    } for exp in verified]
    return verified, risks, [{"id": exp.id, "title": exp.title} for exp in candidates]


def _preflight(ctx: WorkflowContext, verified: list[Experience]) -> tuple[list[dict], list[dict]]:
    """Experience checks run before approval, always with READ permissions."""
    executor = ctx.executor
    if isinstance(executor, GuardedExecutor):
        executor = executor.for_read()
    else:
        executor = GuardedExecutor(executor, SafetyMode.read,
                                   extra_allowed=ctx.manifest.read_only_commands,
                                   platform=target_platform(ctx.env))
    results: list[dict] = []
    blocking: list[dict] = []
    for exp in verified:
        if exp.status != "verified":
            continue
        for pc in exp.preflight_checks:
            result = executor.run(pc.check, timeout=60)
            entry = {
                "experience": exp.id,
                "check": pc.check,
                "note": pc.note,
                "status": "PASS" if result.ok else "FAIL",
                "exit_code": result.exit_code,
            }
            results.append(entry)
            if not result.ok and exp.severity == "high":
                blocking.append(entry)
    return results, blocking


def _collect_service_logs(ctx: WorkflowContext) -> list[str]:
    """Tail every declared service log channel into evidence (failure only).

    The 2026-10-13 pilot's root cause lived only in `docker logs`; this puts
    the container's own output into the run record without any docker-specific
    code in the CLI — the manifest declares the channel.
    """
    names: list[str] = []
    for svc in ctx.manifest.services.values():
        if service_scope(svc, ctx.env) is not None:
            continue  # out of scope for this environment
        if not svc.logs:
            continue
        executor = ctx.executor_for(svc)  # collect from the service's host
        if isinstance(executor, GuardedExecutor):
            executor = executor.for_read()
        parts: list[str] = []
        channels = [log_tail(p, target_platform(ctx.env, svc.host)) for p in svc.logs.paths]
        if svc.logs.command:
            channels.append(svc.logs.command)
        for cmd in channels:
            result = executor.run(cmd, timeout=30)
            output = ctx.recorder.redact(log_output(result))
            label = "[log command]" if cmd == svc.logs.command else cmd
            parts.append(f"$ {label}\n{output or '(no output)'}")
        if parts:
            name = f"service-{svc.name}-logs.txt"
            ctx.recorder.add_evidence(name, full_evidence_text("\n\n".join(parts)))
            names.append(name)
    return names
