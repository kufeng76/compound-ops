"""Feedback configuration: ~/.compoundops/feedback.yaml + env overrides."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import yaml

from compoundops.feedback.github import valid_repo

DEFAULT_GITHUB_REPO = "kufeng76/compound-ops"
DEFAULT_LABELS = ["agent-feedback"]
TOKEN_ENV_VARS = {
    "github": "COMPOUNDOPS_GITHUB_TOKEN",
    "gitlab": "COMPOUNDOPS_GITLAB_TOKEN",
}
TOKEN_ENV_VAR = TOKEN_ENV_VARS["gitlab"]  # legacy name from the GitLab era


class FeedbackConfigError(Exception):
    """Raised when feedback.yaml exists but cannot be parsed."""


def config_home(env: Mapping[str, str] | None = None) -> Path:
    env = env if env is not None else os.environ
    return Path(env.get("COMPOUNDOPS_HOME") or Path.home() / ".compoundops")


@dataclass
class FeedbackConfig:
    gitlab_url: str = ""
    project_path: str = ""
    labels: list[str] = field(default_factory=lambda: list(DEFAULT_LABELS))
    token: str | None = None
    provider: str = "github"          # "github" | "gitlab"
    github_repo: str = DEFAULT_GITHUB_REPO
    use_gh: bool = False              # with no token, borrow a logged-in `gh` CLI


def gh_auth_token() -> str | None:
    """Token from a logged-in `gh` CLI; None when gh is absent or logged out."""
    try:
        proc = subprocess.run(["gh", "auth", "token"],
                              capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    token = (proc.stdout or "").strip()
    if proc.returncode != 0 or not token or "\n" in token:
        return None
    return token


def load_config(home: Path | None = None,
                env: Mapping[str, str] | None = None) -> FeedbackConfig:
    env = env if env is not None else os.environ
    home = home if home is not None else config_home(env)
    cfg = FeedbackConfig()
    path = home / "feedback.yaml"
    if path.is_file():
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            raise FeedbackConfigError(f"{path}: invalid YAML: {exc}") from exc
        if not isinstance(data, dict):
            raise FeedbackConfigError(
                f"{path}: expected a mapping at the top level")
        provider = data.get("provider")
        if provider is None:
            # a GitLab-era file names its target; anything else is GitHub
            provider = ("gitlab" if data.get("gitlab_url") or data.get("project_path")
                        else "github")
        provider = str(provider)
        if provider not in TOKEN_ENV_VARS:
            raise FeedbackConfigError(
                f"{path}: provider must be 'github' or 'gitlab', got {provider!r}")
        cfg.provider = provider
        if data.get("github_repo"):
            cfg.github_repo = str(data["github_repo"])
        if not valid_repo(cfg.github_repo):
            raise FeedbackConfigError(
                f"{path}: github_repo must look like owner/repo, "
                f"got {cfg.github_repo!r}")
        if data.get("use_gh") is not None:
            if not isinstance(data["use_gh"], bool):
                raise FeedbackConfigError(f"{path}: use_gh must be true or false")
            cfg.use_gh = data["use_gh"]
        if data.get("gitlab_url"):
            cfg.gitlab_url = str(data["gitlab_url"])
        if data.get("project_path"):
            cfg.project_path = str(data["project_path"])
        raw_labels = data.get("labels")
        if raw_labels:
            if isinstance(raw_labels, (str, int, float)):
                cfg.labels = [str(raw_labels)]
            elif isinstance(raw_labels, list) and all(
                    isinstance(x, (str, int, float)) for x in raw_labels):
                cfg.labels = [str(x) for x in raw_labels]
            else:
                raise FeedbackConfigError(
                    f"{path}: labels must be a scalar or a list of scalars")
        if data.get("token"):
            cfg.token = str(data["token"])
    cfg.token = env.get(TOKEN_ENV_VARS[cfg.provider]) or cfg.token
    if cfg.provider == "github" and not cfg.token and cfg.use_gh:
        cfg.token = gh_auth_token()
    return cfg
