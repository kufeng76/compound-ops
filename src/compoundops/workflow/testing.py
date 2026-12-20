"""test workflow: run the manifest-declared test command (APPLY only)."""

from __future__ import annotations

from compoundops.models.run import RunStatus, RunStep
from compoundops.safety.policy import check_workflow
from compoundops.run.approvals import plan_digest
from compoundops.workflow.base import (
    WorkflowContext, WorkflowResult, gate_protected_apply, record_action_output,
)


def run(ctx: WorkflowContext) -> WorkflowResult:
    ok, reason = check_workflow("test", ctx.mode)
    if not ok:
        return WorkflowResult(RunStatus.blocked, 2, {"blocked": reason}, [reason])

    action = ctx.manifest.test
    if action is None:
        msg = "no test command defined in manifest (test.command)"
        return WorkflowResult(RunStatus.error, 3, {"error": msg}, [msg])

    approved, reason, entries = gate_protected_apply(ctx, task="test", command=action.command)
    if not approved:
        digest = plan_digest(ctx.manifest.project.name, ctx.env_name, "test", action.command)
        ctx.recorder.add_step(RunStep("approval", "blocked", reason))
        ctx.recorder.finish(RunStatus.blocked, problems=[reason])
        return WorkflowResult(RunStatus.blocked, 2,
                              {"blocked": reason, "approval_digest": digest},
                              [reason, f"  approval digest: {digest}"])
    for entry in entries:
        ctx.recorder.record_approval(entry)

    result = ctx.executor.run(
        action.command, timeout=action.timeout, cwd=ctx.action_cwd
    )
    evidence = ctx.recorder.run_dir / "evidence" / record_action_output(
        ctx.recorder, "test", result)
    ctx.recorder.add_step(RunStep(
        "test",
        result.status.value,
        f"exit={result.exit_code} duration={result.duration_s}s",
        evidence=[evidence.name],
    ))
    if result.ok:
        ctx.recorder.finish(RunStatus.successful, resolution="tests passed")
        return WorkflowResult(
            RunStatus.successful, 0,
            {"test": {"exit_code": 0, "passed": True, "evidence": str(evidence)}},
            [f"tests passed ({result.duration_s}s)", f"  run record: {ctx.recorder.run_dir}"],
        )
    problem = f"test command failed (exit={result.exit_code})"
    ctx.recorder.finish(RunStatus.failed, problems=[problem],
                        resolution="investigate test-output.txt evidence")
    return WorkflowResult(
        RunStatus.failed, 1,
        {"test": {"exit_code": result.exit_code, "passed": False, "evidence": str(evidence)},
         "problems": [problem]},
        [problem, f"  evidence: {evidence}", f"  run record: {ctx.recorder.run_dir}"],
    )
