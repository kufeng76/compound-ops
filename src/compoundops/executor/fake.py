"""FakeExecutor: deterministic, hermetic executor for tests and demos.

Never touches the system. Response resolution order per command:
1. exact match in `script` (int exit code, (exit, stdout), or (exit, stdout, stderr))
2. `policy` callable: cmd -> exit code, (exit_code, stdout), or (exit_code, stdout, stderr)
3. success (exit 0, empty output)
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from compoundops.models.execution import CommandResult, ExecStatus


class FakeExecutor:
    host = "fake"

    def __init__(
        self,
        script: dict[str, int | tuple[int, str] | tuple[int, str, str]] | None = None,
        policy: Callable[[str], int | tuple[int, str] | tuple[int, str, str]] | None = None,
    ) -> None:
        self.script = script or {}
        self.policy = policy
        self.calls: list[CommandResult] = []

    def run(
        self,
        command: str,
        *,
        timeout: int = 300,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
    ) -> CommandResult:
        if command in self.script:
            scripted = self.script[command]
        elif self.policy is not None:
            scripted = self.policy(command)
        else:
            scripted = 0
        if isinstance(scripted, tuple):
            if len(scripted) == 3:
                exit_code, stdout, stderr = scripted
            else:
                exit_code, stdout = scripted
                stderr = ""
        else:
            exit_code, stdout, stderr = scripted, "", ""
        now = datetime.now().astimezone().isoformat(timespec="seconds")
        result = CommandResult(
            command=command,
            argv=["fake", "-c", command],
            host=self.host,
            status=ExecStatus.successful if exit_code == 0 else ExecStatus.failed,
            exit_code=exit_code,
            stdout=stdout,
            stderr=stderr,
            started_at=now,
            finished_at=now,
            duration_s=0.0,
        )
        self.calls.append(result)
        return result
