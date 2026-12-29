"""LoggingExecutor: records every executed command into the run's commands.log."""

from __future__ import annotations

from dataclasses import replace

from compoundops.models.execution import CommandResult
from compoundops.run.recorder import RunRecorder


class LoggingExecutor:
    def __init__(self, inner: object, recorder: RunRecorder, *,
                 private_probes: set[str] | None = None) -> None:
        self.inner = inner
        self.recorder = recorder
        self.private_probes = private_probes or set()

    @property
    def host(self) -> str:
        return getattr(self.inner, "host", "local")

    def run(
        self,
        command: str,
        *,
        timeout: int = 300,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        result = self.inner.run(command, timeout=timeout, cwd=cwd, env=env)
        # A reviewed probe can still embed a signed URL or sensitive arguments.
        entry = replace(result, command="[health probe]") if command in self.private_probes else result
        self.recorder.log_command(entry)
        return result
