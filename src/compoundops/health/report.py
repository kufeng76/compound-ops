"""One observation per in-scope service, dependency or disk rule."""
from __future__ import annotations

from dataclasses import dataclass

_NEXT = {
    "not_configured": "Add a read-only check for each missing item.",
    "transport": "Check SSH connectivity and access to the selected target.",
    "timeout": "Check response time and the probe timeout.",
    "command_missing": "Check that the probe is installed on the selected target.",
    "execution_error": "Check the probe command and permissions on the selected target.",
    "invalid_response": "Check that the probe returns a valid response.",
    "redirect": "Check where the request went and use a page that confirms readiness.",
    "unexpected_status": "Check the endpoint, access rights and expected HTTP status.",
    "response_too_large": "Use a smaller response for the content check.",
    "content_mismatch": "Check the application response against the expected content.",
    "check_failed": "Review the failed check and the component logs.",
    "disk_threshold": "Review space usage on this filesystem.",
    "invalid_threshold": "Set the disk warning threshold between 1 and 100.",
    "disk_unavailable": "Check the disk path and read permissions on this target.",
}


@dataclass
class CheckResult:
    name: str
    status: str  # PASS, FAIL, WARN, UNKNOWN or SKIPPED
    detail: str
    reason: str
    location: str = "local"
    required: bool = True
    http_status: int | None = None
    evidence: str | None = None

    @property
    def attempted(self) -> bool:
        return self.reason not in ("not_configured", "out_of_scope")

    @property
    def collected(self) -> bool:
        return self.evidence is not None

    @property
    def next_step(self) -> str | None:
        return _NEXT.get(self.reason)

    def to_dict(self) -> dict:
        # Keep the legacy key, never echo command arguments or response bodies.
        return {"name": self.name, "status": self.status, "detail": self.detail,
                "reason": self.reason, "required": self.required, "location": self.location,
                "command": None, "attempted": self.attempted, "collected": self.collected,
                "evidence": self.evidence, "http_status": self.http_status,
                "next_step": self.next_step}


@dataclass
class ServiceHealth:
    name: str
    checks: list[CheckResult]
    host: str = ""

    @property
    def status(self) -> str:
        check = self.checks[0]
        return {"PASS": "READY", "FAIL": "FAILED", "WARN": "DEGRADED"}.get(
            check.status, check.status)

    def to_dict(self) -> dict:
        return {"name": self.name, "status": self.status, "host": self.host,
                "checks": [c.to_dict() for c in self.checks]}


@dataclass
class DependencyHealth:
    name: str
    check: CheckResult

    def to_dict(self) -> dict:
        return {"name": self.name, "check": self.check.to_dict()}


@dataclass
class DiskHealth:
    path: str
    percent: int | None
    warn_percent: int
    check: CheckResult

    def to_dict(self) -> dict:
        return {**self.check.to_dict(), "path": self.path, "percent": self.percent,
                "warn_percent": self.warn_percent}


@dataclass
class HealthReport:
    services: list[ServiceHealth]
    dependencies: list[DependencyHealth]
    disks: list[DiskHealth]
    default_disk: bool

    def service(self, name: str) -> ServiceHealth:
        return next(s for s in self.services if s.name == name)

    @property
    def resources(self) -> dict:
        return {"disk_percent": max((d.percent for d in self.disks if d.percent is not None),
                                    default=None),
                "disk_raw": "", "default_disk": self.default_disk,
                "disk_paths": [d.to_dict() for d in self.disks]}

    @property
    def warnings(self) -> list[str]:
        return [d.check.detail for d in self.disks if d.check.status in ("WARN", "UNKNOWN")]

    @property
    def checks(self) -> list[CheckResult]:
        return ([c for s in self.services for c in s.checks]
                + [d.check for d in self.dependencies] + [d.check for d in self.disks])

    @property
    def active(self) -> list[CheckResult]:
        return [c for c in self.checks if c.status != "SKIPPED"]

    @property
    def collection(self) -> str:
        active = self.active
        count = sum(c.collected for c in active)
        if not count:
            return "unavailable"
        return "complete" if count == len(active) else "partial"

    @property
    def coverage(self) -> dict:
        active = self.active
        total = len(active)
        passed = sum(c.status == "PASS" for c in active)
        abnormal = sum(c.status in ("FAIL", "WARN") for c in active)
        verified = passed + abnormal
        return {"expected": total, "attempted": sum(c.attempted for c in active),
                "verified": verified, "passed": passed, "abnormal": abnormal,
                "unknown": total - verified, "skipped": len(self.checks) - total,
                "percent": round(100 * verified / total, 1) if total else None}

    def has_project_check(self, *, required_only: bool = False) -> bool:
        # A filesystem measurement alone cannot certify an empty manifest.
        declared = [c for s in self.services for c in s.checks]
        declared.extend(d.check for d in self.dependencies)
        if not self.default_disk:
            declared.extend(d.check for d in self.disks)
        return any(c.status != "SKIPPED" and (c.required or not required_only) for c in declared)

    @property
    def overall(self) -> str:
        if any(s.status == "FAILED" and s.checks[0].required for s in self.services):
            return "FAILED"
        active = self.active
        if any(c.status in ("FAIL", "WARN") for c in active):
            return "DEGRADED"
        if not self.required_ready or any(c.status == "UNKNOWN" for c in active):
            return "UNKNOWN"
        return "READY"

    @property
    def required_ready(self) -> bool:
        required = [c for c in self.active if c.required]
        return self.has_project_check(required_only=True) and all(c.status == "PASS" for c in required)

    @property
    def default_failure(self) -> bool:
        # Keep legacy nonzero exits for required service probes that could not run.
        return any(c.required and (c.status == "FAIL" or (
            c.status == "UNKNOWN" and c.attempted and c.reason != "redirect"
        )) for s in self.services for c in s.checks)

    def to_dict(self) -> dict:
        return {"overall": self.overall, "collection": self.collection,
                "coverage": self.coverage, "required_ready": self.required_ready,
                "services": [s.to_dict() for s in self.services],
                "dependencies": [d.to_dict() for d in self.dependencies],
                "resources": self.resources, "warnings": self.warnings}
