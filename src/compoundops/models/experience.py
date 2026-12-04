"""Experience domain model (docs/experience-loop.md section 2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

TASKS = {"inspect", "test", "verify", "health", "deploy", "diagnose",
         "rollback", "generic"}
SEVERITIES = {"high", "medium", "low"}
STATUSES = {"candidate", "verified", "deprecated"}


@dataclass
class PreflightCheck:
    """A machine-runnable check from an experience: command must exit 0."""

    check: str
    note: str = ""

    def to_dict(self) -> dict:
        return {"check": self.check, "note": self.note}


@dataclass
class Experience:
    id: str  # "" until the store assigns one
    title: str
    task: str
    components: list[str]
    environments: list[str]
    symptoms: list[str]
    tags: list[str]
    severity: str
    root_cause: str
    resolution: str
    verification: list[str]
    prevention: list[str]
    preflight_checks: list[PreflightCheck]
    status: str
    created: str
    updated: str
    source_run: str | None = None
    verified_at: str | None = None
    deprecated_reason: str | None = None
    path: Path | None = None
    body: str = ""
    # provenance: "" for locally-learned entries; org entries
    # carry the library scope they were loaded from
    scope: str = ""  # "" | "project" | "personal" | "org-shared" | "org-team"
    source_project: str | None = None
    source_id: str | None = None
    promoted_at: str | None = None

    @classmethod
    def draft(
        cls,
        *,
        title: str,
        task: str,
        components: list[str],
        environments: list[str],
        symptoms: list[str],
        tags: list[str],
        severity: str,
        root_cause: str,
        resolution: str,
        verification: list[str],
        prevention: list[str],
        preflight_checks: list[PreflightCheck],
        source_run: str | None,
    ) -> Experience:
        today = date.today().isoformat()
        return cls(
            id="", title=title, task=task, components=components,
            environments=environments, symptoms=symptoms, tags=tags,
            severity=severity, root_cause=root_cause, resolution=resolution,
            verification=verification, prevention=prevention,
            preflight_checks=preflight_checks, status="candidate",
            created=today, updated=today, source_run=source_run,
        )

    def frontmatter_dict(self) -> dict:
        d = {
            "id": self.id,
            "title": self.title,
            "task": self.task,
            "components": self.components,
            "environments": self.environments,
            "symptoms": self.symptoms,
            "tags": self.tags,
            "severity": self.severity,
            "root_cause": self.root_cause,
            "resolution": self.resolution,
            "verification": self.verification,
            "prevention": self.prevention,
            "preflight_checks": [c.to_dict() for c in self.preflight_checks],
            "status": self.status,
            "created": self.created,
            "updated": self.updated,
        }
        if self.source_run is not None:
            d["source_run"] = self.source_run
        if self.verified_at is not None:
            d["verified_at"] = self.verified_at
        if self.source_project is not None:
            d["source_project"] = self.source_project
        if self.source_id is not None:
            d["source_id"] = self.source_id
        if self.promoted_at is not None:
            d["promoted_at"] = self.promoted_at
        if self.deprecated_reason is not None:
            d["deprecated_reason"] = self.deprecated_reason
        return d
