"""Shared stdlib HTTP transport and error type for feedback trackers.

No third-party dependencies. The transport is injectable so client tests never
touch the network: ``transport(method, url, headers, body) -> (status, payload)``.
"""

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from typing import Callable


class FeedbackAPIError(Exception):
    """A tracker API failure, classified by `kind`.

    kinds: "network", "auth", "forbidden", "rate_limited", "not_found",
    "bad_request", "server", "unknown"
    """

    def __init__(self, kind: str, status: int | None, message: str):
        super().__init__(f"{kind}: {message}")
        self.kind = kind
        self.status = status
        self.message = message


def urllib_transport(method: str, url: str, headers: dict,
                     body: dict | None) -> tuple:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace") or "{}"
            status = resp.status
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") or "{}"
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = {}
        return exc.code, payload
    except (urllib.error.URLError, http.client.HTTPException, OSError) as exc:
        raise FeedbackAPIError("network", None, str(exc)) from exc
    try:
        return status, json.loads(raw)
    except ValueError as exc:
        raise FeedbackAPIError("network", None,
                               f"non-JSON response: {exc}") from exc


Transport = Callable[[str, str, dict, "dict | None"], tuple]
