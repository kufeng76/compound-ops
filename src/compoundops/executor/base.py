"""Executor protocol: the deterministic execution surface.

Agent decides, tools execute. Executors never reason; they run argv+cwd+env
shaped commands and return structured results. Future executors
(AnsibleRunner / Docker / Kubernetes) implement the same Protocol.
"""

from __future__ import annotations

from typing import Protocol

from compoundops.models.execution import CommandResult


class Executor(Protocol):
    def run(
        self,
        command: str,
        *,
        timeout: int = 300,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult: ...
