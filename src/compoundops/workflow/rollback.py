"""rollback workflow: run the manifest-declared rollback command.

Mirrors deploy's plan-first shape: plan mode shows what would run, APPLY
executes it, protected environments require explicit --approve. Output is
always captured to evidence (the pilot lesson: failures must leave their
logs behind).
"""

from __future__ import annotations

from compoundops.models.run import RunStatus, RunStep
from compoundops.safety.policy import check_approval, check_workflow
from compoundops.workflow.base import (
    WorkflowContext,
    WorkflowResult,
    gate_protected_apply,
    record_action_output,
)


def run(ctx: WorkflowContext) -> WorkflowResult:
    ok, reason = check_workflow("rollback", ctx.mode)
    if not ok:
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": reason}, [reason])

    action = ctx.manifest.rollback
    if action is None:
        msg = "no rollback command defined in manifest (rollback.command)"
        return WorkflowResult(RunStatus.error, 3, {"error": msg}, [msg])

    if ctx.mode.value == "plan":
        ctx.recorder.add_step(RunStep("plan", "successful", "plan generated (plan-only run)"))
        ctx.recorder.finish(RunStatus.successful,
                            resolution="plan generated, nothing executed")
        return WorkflowResult(RunStatus.successful, 0,
                              {"rollback": {"command": action.command, "executed": False}},
                              [f"rollback plan for {ctx.manifest.project.name}/{ctx.env_name}:",
                               f"  $ {action.command}  (timeout {action.timeout}s)",
                               "  re-run with --mode apply to execute"])

    approved, approval_msg, approval_entries = gate_protected_apply(
        ctx, task="rollback", command=action.command)
    if not approved:
        ctx.recorder.add_step(RunStep("approval", "blocked", approval_msg))
        ctx.recorder.finish(RunStatus.blocked, problems=[approval_msg],
                            resolution="relay the printed approve command to "
                                       "the human's terminal; single use")
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": approval_msg},
                              [approval_msg])
    for approval in approval_entries:
        ctx.recorder.record_approval(approval)

    result = ctx.executor.run(action.command, timeout=action.timeout, cwd=ctx.action_cwd)
    output_evidence = record_action_output(ctx.recorder, "rollback", result)
    ctx.recorder.add_step(RunStep(
        "rollback", result.status.value,
        f"exit={result.exit_code} duration={result.duration_s}s",
        evidence=[output_evidence]))
    if result.ok:
        ctx.recorder.finish(RunStatus.successful, resolution="rollback completed")
        return WorkflowResult(RunStatus.successful, 0,
                              {"rollback": {"exit_code": 0, "executed": True}},
                              [f"rollback {ctx.manifest.project.name}/{ctx.env_name}: executed",
                               f"  run record: {ctx.recorder.run_dir}"])
    problem = f"rollback command failed (exit={result.exit_code})"
    ctx.recorder.finish(RunStatus.failed, problems=[problem],
                        resolution=f"inspect evidence/{output_evidence}")
    return WorkflowResult(RunStatus.failed, 1,
                          {"rollback": {"exit_code": result.exit_code, "executed": True}},
                          [problem,
                           f"  evidence: {ctx.recorder.run_dir}/evidence/{output_evidence}",
                           f"  run record: {ctx.recorder.run_dir}"])
