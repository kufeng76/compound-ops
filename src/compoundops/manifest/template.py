"""Packaged project-ops manifest templates (the init scaffold family).

The canonical copies ship inside the package (so `compoundops init` works from
any install); the repo-level templates/project-ops.yaml is the browsable copy
of `default.yaml`, kept identical by test.
"""

from __future__ import annotations

from importlib.resources import files

TEMPLATE_NAMES = ("default", "empty", "compose", "scripts", "web-service",
                  "platform-cli", "ibmc", "mysql", "postgres", "ai-service")

# Wrapper scripts scaffolded into scripts/ per template by `compoundops init`.
TEMPLATE_WRAPPERS: dict[str, tuple[str, ...]] = {
    "platform-cli": ("paas-status", "paas-deploy", "paas-rollback", "paas-logs"),
    "ibmc": ("ibmc-status", "ibmc-install-os"),
    "mysql": ("mysql-status", "mysql-backup"),
    "postgres": ("postgres-status", "postgres-backup"),
}

# Back-compat export (tests import it): the platform-cli wrapper family.
WRAPPER_NAMES = TEMPLATE_WRAPPERS["platform-cli"]


def template_path(name: str = "default"):
    if name not in TEMPLATE_NAMES:
        raise ValueError(
            f"unknown template {name!r} (available: {', '.join(TEMPLATE_NAMES)})"
        )
    return files("compoundops.manifest").joinpath("templates", f"{name}.yaml")


def wrapper_path(name: str):
    known = [n for names in TEMPLATE_WRAPPERS.values() for n in names]
    if name not in known:
        raise ValueError(
            f"unknown wrapper {name!r} (available: {', '.join(known)})")
    return files("compoundops.manifest").joinpath(
        "templates", "wrappers", f"{name}.sh")
