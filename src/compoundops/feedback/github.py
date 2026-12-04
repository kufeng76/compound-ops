"""Thin GitHub REST client for the feedback command (issues only).

No third-party dependencies (stdlib urllib). The HTTP layer is the shared
injectable transport from `compoundops.feedback.transport`, so tests never
touch the network. Result dicts use the same keys as the GitLab client
(`iid`, `web_url`) so the feedback service stays tracker-neutral.
"""

from __future__ import annotations

import urllib.parse

from compoundops import __version__
from compoundops.feedback.transport import (
    FeedbackAPIError,
    urllib_transport,
)

DEFAULT_BASE_URL = "https://api.github.com"
DEDUP_WINDOW = 100  # dedup scans this many most-recent open issues


def valid_repo(repo: str) -> bool:
    """True for the `owner/repo` shape GitHub's REST paths need."""
    owner, _, name = repo.partition("/")
    return bool(owner and name and "/" not in name)


def _kind_for_status(status: int, message: str) -> str:
    if status == 429 or (status == 403 and "rate limit" in message.lower()):
        return "rate_limited"
    if status == 401:
        return "auth"
    if status == 403:
        return "forbidden"
    if status == 404:
        return "not_found"
    if status == 422:
        return "bad_request"
    if status >= 500:
        return "server"
    return "unknown"


def _message_of(payload) -> str:
    if not isinstance(payload, dict):
        return ""
    message = str(payload.get("message") or "")
    errors = payload.get("errors")
    if isinstance(errors, list) and errors:
        details = "; ".join(
            str(e.get("message", e)) if isinstance(e, dict) else str(e)
            for e in errors)
        message = f"{message} ({details})" if message else details
    return message


class GitHubClient:
    def __init__(self, repo: str, token: str,
                 transport=urllib_transport):
        if not valid_repo(repo):
            raise ValueError(f"github repo must look like owner/repo, got {repo!r}")
        self.repo = repo
        self.token = token
        self._transport = transport

    def _headers(self, json_body: bool = False) -> dict:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": f"compoundops/{__version__}",
        }
        if json_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _call(self, method: str, path: str, body: dict | None = None):
        status, payload = self._transport(
            method, f"{DEFAULT_BASE_URL}{path}",
            self._headers(body is not None), body)
        if status >= 400:
            message = _message_of(payload) or f"HTTP {status}"
            raise FeedbackAPIError(_kind_for_status(status, message),
                                   status, message)
        return payload

    def search_open_issues(self, title: str) -> list[dict]:
        """Open issues whose title exactly equals `title` (pull requests excluded)."""
        query = urllib.parse.urlencode({
            "state": "open", "per_page": DEDUP_WINDOW,
            "sort": "created", "direction": "desc"})
        payload = self._call("GET", f"/repos/{self.repo}/issues?{query}")
        issues = payload if isinstance(payload, list) else []
        return [{"iid": i["number"], "web_url": i["html_url"], "title": i["title"]}
                for i in issues
                if i.get("title") == title and "pull_request" not in i]

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict:
        payload = self._call("POST", f"/repos/{self.repo}/issues", {
            "title": title, "body": body, "labels": list(labels)})
        return {"iid": payload["number"], "web_url": payload["html_url"]}

    def add_comment(self, number: int, body: str) -> None:
        self._call("POST", f"/repos/{self.repo}/issues/{number}/comments",
                   {"body": body})
