"""LoggingExecutor: records every executed command into the run's commands.log."""

from __future__ import annotations

from compoundops.models.execution import CommandResult
from compoundops.run.recorder import RunRecorder


class LoggingExecutor:
    def __init__(self, inner: object, recorder: RunRecorder) -> None:
        self.inner = inner
        self.recorder = recorder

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
        self.recorder.log_command(result)
        return result
