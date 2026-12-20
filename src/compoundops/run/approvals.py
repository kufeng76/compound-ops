"""Approval chain: plan digest + per-checkout ledger.

The ledger is the out-of-band human act: `compoundops approve` (TTY-gated,
see cli) appends entries; a protected-apply gate verifies and consumes
them. Scope is the local checkout — `.ops` travels with the clone, like
run.lock; cross-machine coordination is the run record's job, not this
file's.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from compoundops.run.recorder import exclusive_guard


def plan_digest(project: str, env: str, task: str, command: str) -> str:
    """Stable identity of the exact change being approved — the human
    approves THIS command on THIS environment, not a blanket permission."""
    payload = f"{project}|{env}|{task}|{command}".encode()
    return hashlib.sha256(payload).hexdigest()[:16]


def ledger_path(root: str | Path) -> Path:
    return Path(root) / ".ops" / "approvals" / "ledger.jsonl"


def _parse_dt(value: str) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else None


@dataclass
class Verification:
    ok: bool
    message: str
    entries: list[dict]


class ApprovalLedger:
    """Checkout-local approvals. Serialize appends and atomic consumption."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, entry: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with exclusive_guard(self.path.parent / ".ledger.guard"):
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(entry) + "\n")

    def _rows(self) -> list[tuple[str, dict | None]]:
        if not self.path.is_file():
            return []
        rows = []
        for line in self.path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                row = None
            # Preserve non-record lines for audit. They never grant approval.
            rows.append((line, row if isinstance(row, dict) else None))
        return rows

    def find_valid(self, digest: str, env: str, task: str, *,
                   now: datetime) -> list[dict]:
        out = []
        for _, row in self._rows():
            if row is None:
                continue
            actor = row.get("actor")
            if (row.get("consumed") is not False or row.get("via") != "tty"
                    or not isinstance(actor, str) or actor.strip().casefold() in ("", "unknown")):
                continue
            if (row.get("digest") != digest or row.get("env") != env
                    or row.get("task") != task):
                continue
            recorded = _parse_dt(str(row.get("at") or ""))
            if recorded is None or recorded > now:
                continue
            expires = _parse_dt(str(row.get("expires_at") or ""))
            if expires is None or expires <= now or expires - recorded > timedelta(days=1):
                continue
            out.append(row)
        return out

    def consume(self, entries: list[dict]) -> bool:
        """Fail closed if any selected approval changed before consumption."""
        if not entries or not self.path.is_file():
            return False
        with exclusive_guard(self.path.parent / ".ledger.guard"):
            rows = self._rows()
            now = datetime.now().astimezone()
            for entry in entries:
                expires = _parse_dt(str(entry.get("expires_at") or ""))
                if expires is None or expires <= now:
                    return False
                if not any(row is not None and row.get("consumed") is False and row == entry
                           for _, row in rows):
                    return False

            # Write privately, then close before replacement (also on Windows).
            tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", delete=False,
                                              dir=self.path.parent)
            try:
                with tmp:
                    for line, row in rows:
                        if row is not None and row in entries:
                            line = json.dumps({**row, "consumed": True})
                        tmp.write(line + "\n")
                os.replace(tmp.name, self.path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            return True


def verify_for_apply(
    path: str | Path, *, digest: str, env: str, task: str,
    now: datetime, two_person: bool = False,
) -> tuple[bool, str, list[dict]]:
    """Gate check for a protected apply: enough valid unconsumed entries?
    Returns (ok, message, entries-to-consume); on ok the caller consumes."""
    ledger = ApprovalLedger(path)
    hits = ledger.find_valid(digest, env, task, now=now)
    hint = (f"human approval required — in YOUR terminal run: "
            f"compoundops approve --env {env} --task {task} --digest {digest}")
    if two_person:
        actors: dict[str, dict] = {}
        for entry in hits:
            actors.setdefault(entry["actor"].strip(), entry)
        if len(actors) < 2:
            return False, (
                f"two-person review configured for environment '{env}': "
                f"{len(actors)} distinct approver(s) found, need 2. {hint}"
                f" (once per person)"), hits
        return True, "", list(actors.values())[:2]
    if not hits:
        return False, hint, []
    return True, "", hits[:1]
