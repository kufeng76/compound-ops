"""Deterministic safety policy: mode gates and approval gates.

The skill text reinforces these rules; this module enforces them in code.
"""

from __future__ import annotations

from enum import Enum

from compoundops.models.manifest import EnvironmentSpec


class SafetyMode(Enum):
    read = "read"
    plan = "plan"
    apply = "apply"


# Minimum mode each workflow needs to run at all. Deploy and rollback in
# `plan` produce a plan only; executing requires `apply` (enforced inside
# the workflows).
_WORKFLOW_MIN_MODE = {
    "inspect": SafetyMode.read,
    "verify": SafetyMode.read,
    "health": SafetyMode.read,
    "diagnose": SafetyMode.read,
    "deploy": SafetyMode.plan,
    "test": SafetyMode.apply,
    "rollback": SafetyMode.plan,
    "run": SafetyMode.apply,
}


def check_workflow(workflow: str, mode: SafetyMode) -> tuple[bool, str]:
    """Return (allowed, reason). Reason is human-readable on denial."""
    minimum = _WORKFLOW_MIN_MODE.get(workflow)
    if minimum is None:
        return False, f"unknown workflow '{workflow}'"
    order = [SafetyMode.read, SafetyMode.plan, SafetyMode.apply]
    if order.index(mode) < order.index(minimum):
        return (
            False,
            f"workflow '{workflow}' requires --mode {minimum.value} or higher "
            f"(got {mode.value})",
        )
    return True, ""


def check_approval(env: EnvironmentSpec, mode: SafetyMode) -> tuple[bool, str]:
    """Return (approval_required, reason) for this environment + mode."""
    if env.protected and mode is SafetyMode.apply:
        return (
            True,
            f"environment '{env.name}' is protected: APPLY requires explicit "
            f"human approval — pass --approve only after the user approved the plan",
        )
    return False, ""
