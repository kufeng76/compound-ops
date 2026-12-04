"""Feedback orchestration: compose, redact, dedup, submit or save a draft.

`submit_feedback` never raises for remote-side problems (no token, network,
API errors) — those degrade to a local draft under
`<home>/feedback/outbox/`. It only raises OSError (outbox unwritable) and
FeedbackConfigError (unparseable feedback.yaml, when config is not injected).
"""

from __future__ import annotations

import os
import platform
import re
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from compoundops import __version__
from compoundops.feedback.config import (
    TOKEN_ENV_VARS,
    FeedbackConfig,
    config_home,
    load_config,
)
from compoundops.feedback.gitlab import GitLabClient
from compoundops.feedback.github import GitHubClient
from compoundops.feedback.transport import FeedbackAPIError
from compoundops.manifest.loader import ManifestError, load_manifest
from compoundops.run.redactor import redact

# Credential shapes that must never reach an issue body or an outbox draft:
# GitLab tokens and the classic / fine-grained GitHub token families.
_TOKEN_SHAPES = re.compile(
    r"\b(?:glp(?:at|tt)[-\w]{10,}|gh[pousr]_[A-Za-z0-9]{30,}"
    r"|github_pat_[A-Za-z0-9_]{20,})\b")


@dataclass
class FeedbackResult:
    result: str  # "created" | "commented" | "saved_locally"
    iid: int | None = None
    url: str | None = None
    draft_path: str | None = None
    reason: str | None = None

    def to_dict(self) -> dict:
        return {k: v for k, v in {
            "result": self.result, "iid": self.iid, "url": self.url,
            "draft_path": self.draft_path, "reason": self.reason,
        }.items() if v is not None}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:40]
    return slug or "feedback"


def _secret_values(project_dir: Path) -> list[str]:
    """Values of manifest-declared secret env vars, best-effort."""
    if not (project_dir / ".ops" / "project-ops.yaml").is_file():
        return []
    try:
        manifest = load_manifest(project_dir)
    except ManifestError:
        return []
    return [os.environ[name] for name in manifest.secrets
            if os.environ.get(name)]


def _redact_text(text: str, extra: list[str]) -> str:
    out = _TOKEN_SHAPES.sub("***REDACTED***", text)
    return redact(out, extra_secret_values=extra)


def _compose_body(body: str, command: str | None, run_id: str | None,
                  project_dir: Path, now: datetime) -> str:
    lines = [
        body,
        "",
        "---",
        f"compoundops {__version__} | "
        f"Python {sys.version_info.major}.{sys.version_info.minor} | "
        f"{platform.system()} | project: {project_dir.name} | "
        f"{now.isoformat(timespec='seconds')}",
    ]
    if command:
        lines.append(f"command: `{command}`")
    if run_id:
        lines.append(f"run-id: {run_id}")
    return "\n".join(lines)


def _summary(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line:
            return line[:200]
    return ""


def _token_env(config: FeedbackConfig) -> str:
    return "$" + TOKEN_ENV_VARS[config.provider]


def make_client(config: FeedbackConfig) -> GitLabClient | GitHubClient:
    """The tracker client for `config.provider` (tests inject their own)."""
    if config.provider == "gitlab":
        return GitLabClient(config.gitlab_url, config.token, config.project_path)
    return GitHubClient(config.github_repo, config.token)


def _reason_for(exc: FeedbackAPIError, home: Path,
                config: FeedbackConfig) -> str:
    yaml_path = f"{home}/feedback.yaml"
    if config.provider == "gitlab":
        not_found = f"404 — check project_path/gitlab_url in {yaml_path}"
        forbidden = ("403 — the token may not file issues on "
                     f"{config.project_path}")
    else:
        not_found = (f"404 — check github_repo in {yaml_path}; a private repo "
                     "also answers 404 when the token cannot see it")
        forbidden = ("403 — the token may not file issues on "
                     f"{config.github_repo} (a fine-grained token needs "
                     "Issues: Read and write)")
    text = {
        "auth": "401 — token invalid or expired; check "
                f"{_token_env(config)} or `token:` in feedback.yaml",
        "not_found": not_found,
        "forbidden": forbidden,
        "rate_limited": "rate limited — wait a minute, then re-run",
        "network": "network error",
        "server": f"{config.provider} server error",
        "bad_request": f"{config.provider} rejected the issue",
        "unknown": f"{config.provider} API error",
    }.get(exc.kind, f"{config.provider} API error")
    detail = f" ({exc.message})" if exc.message else ""
    return text + detail


def _save_draft(home: Path, title: str, kind: str, command: str | None,
                run_id: str | None, body: str, now: datetime) -> Path:
    outbox = home / "feedback" / "outbox"
    outbox.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d-%H%M%S")
    path = outbox / f"{stamp}-{_slugify(title)}.md"
    n = 1
    while path.exists():
        n += 1
        path = outbox / f"{stamp}-{_slugify(title)}-{n}.md"
    meta = [
        f"title: {title}",
        f"kind: {kind}",
        f"command: {command or '-'}",
        f"run-id: {run_id or '-'}",
        f"saved: {now.isoformat(timespec='seconds')}",
    ]
    path.write_text("\n".join(meta) + "\n\n" + body + "\n", encoding="utf-8")
    return path


def submit_feedback(
    title: str,
    body: str,
    kind: str = "bug",
    command: str | None = None,
    run_id: str | None = None,
    project_dir: str | Path = ".",
    home: Path | None = None,
    config: FeedbackConfig | None = None,
    client: GitLabClient | GitHubClient | None = None,
    now: datetime | None = None,
) -> FeedbackResult:
    now = now or _utc_now()
    project_dir = Path(project_dir)
    home = home if home is not None else config_home()
    config = config if config is not None else load_config(home=home)

    secrets = _secret_values(project_dir)
    title = _redact_text(title.strip(), secrets)
    red_body = _redact_text(body.strip(), secrets)
    full_body = _redact_text(
        _compose_body(red_body, command, run_id, project_dir, now), secrets)

    def save(reason: str) -> FeedbackResult:
        path = _save_draft(
            home, title, kind,
            _redact_text(command, secrets) if command else None,
            _redact_text(run_id, secrets) if run_id else None,
            full_body, now)
        return FeedbackResult("saved_locally", draft_path=str(path),
                              reason=reason)

    if not config.token:
        return save("no token — set "
                    f"{_token_env(config)} or `token:` in {home}/feedback.yaml")
    if config.provider == "gitlab" and not (config.gitlab_url
                                            and config.project_path):
        return save("no feedback target — set gitlab_url and project_path "
                    f"in {home}/feedback.yaml")

    client = client if client is not None else make_client(config)
    try:
        hits = client.search_open_issues(title)
        if hits:
            target = hits[0]
            comment = (
                f"+1 seen again (automated) — "
                f"{now.isoformat(timespec='seconds')} / "
                f"compoundops {__version__} / project `{project_dir.name}`\n\n"
                f"> {_summary(red_body)}"
            )
            comment = _redact_text(comment, secrets)
            client.add_comment(target["iid"], comment)
            return FeedbackResult("commented", iid=target.get("iid"),
                                  url=target.get("web_url"))
        labels = list(config.labels) + [kind]
        try:
            created = client.create_issue(title, full_body, labels)
        except FeedbackAPIError as exc:
            if exc.kind == "bad_request":
                # the token could not apply the labels — retry without them
                created = client.create_issue(title, full_body, [])
            else:
                raise
        return FeedbackResult("created", iid=created["iid"],
                              url=created["web_url"])
    except FeedbackAPIError as exc:
        return save(_reason_for(exc, home, config))
