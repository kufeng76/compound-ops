"""Run domain model: workflow run steps and records."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class RunStatus(Enum):
    """Terminal status of one workflow run.

    `blocked` = denied by safety policy (never started executing).
    """

    successful = "successful"
    failed = "failed"
    timeout = "timeout"
    error = "error"
    blocked = "blocked"


@dataclass
class RunStep:
    name: str
    status: str  # RunStatus or ExecStatus value
    detail: str = ""
    evidence: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"name": self.name, "status": self.status, "detail": self.detail,
                "evidence": self.evidence}
