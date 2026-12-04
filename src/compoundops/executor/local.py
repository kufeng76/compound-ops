"""LocalExecutor: run commands on this machine via /bin/sh."""

from __future__ import annotations

import os

from compoundops.executor._proc import run_process
from compoundops.models.execution import CommandResult


class LocalExecutor:
    host = "local"

    def __init__(self, base_env: dict[str, str] | None = None,
                 workdir: str | None = None) -> None:
        self.base_env = base_env
        # Default cwd for commands run without an explicit one:
        # the factory injects the manifest project root for local envs,
        # mirroring SSHExecutor's spec.workdir default.
        self.workdir = workdir

    def run(
        self,
        command: str,
        *,
        timeout: int = 300,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        argv = ["sh", "-c", command]
        full_env = (
            {**os.environ, **(self.base_env or {}), **(env or {})}
            if (env or self.base_env)
            else None
        )
        return run_process(
            argv, command=command, host=self.host, timeout=timeout,
            cwd=cwd or self.workdir, env=full_env,
        )
