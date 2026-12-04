"""Thin GitLab REST v4 client for the feedback command.

No third-party dependencies (stdlib urllib). The HTTP layer is the shared
injectable transport from `compoundops.feedback.transport`, so tests never
touch the network.
"""

from __future__ import annotations

import urllib.parse
from typing import Callable

from compoundops.feedback.transport import (
    FeedbackAPIError,  # re-exported: the tracker-neutral error type
    urllib_transport as _urllib_transport,
)


def _kind_for_status(status: int) -> str:
    if status in (401, 403):
        return "auth"
    if status == 404:
        return "not_found"
    if status == 400:
        return "bad_request"
    if status >= 500:
        return "server"
    return "unknown"


class GitLabClient:
    def __init__(self, base_url: str, token: str, project_path: str,
                 transport: Callable = _urllib_transport):
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.project_path = project_path
        self._transport = transport

    def _issues_url(self) -> str:
        project = urllib.parse.quote(self.project_path, safe="")
        return f"{self.base_url}/api/v4/projects/{project}/issues"

    def _call(self, method: str, url: str, body: dict | None = None):
        headers = {"PRIVATE-TOKEN": self.token}
        if body is not None:
            headers["Content-Type"] = "application/json"
        status, payload = self._transport(method, url, headers, body)
        if status >= 400:
            message = ""
            if isinstance(payload, dict):
                message = str(payload.get("message")
                              or payload.get("error") or "")
            raise FeedbackAPIError(_kind_for_status(status), status,
                                   message or f"HTTP {status}")
        return payload

    def search_open_issues(self, title: str) -> list[dict]:
        """Open issues whose title exactly equals `title`.

        GitLab `search` is substring-based, so the exact filter runs here.
        """
        query = urllib.parse.urlencode(
            {"search": title, "in": "title", "state": "opened",
             "per_page": 20})
        payload = self._call("GET", f"{self._issues_url()}?{query}")
        issues = payload if isinstance(payload, list) else []
        return [i for i in issues if i.get("title") == title]

    def create_issue(self, title: str, body: str, labels: list[str]) -> dict:
        payload = self._call("POST", self._issues_url(), {
            "title": title,
            "description": body,
            "labels": ",".join(labels),
        })
        return {"iid": payload["iid"], "web_url": payload["web_url"]}

    def add_comment(self, iid: int, body: str) -> None:
        self._call("POST", f"{self._issues_url()}/{iid}/notes",
                   {"body": body})
