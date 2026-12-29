"""Best-effort secret redaction for run records and evidence.

Documented limits (docs/security-model.md section 4): this is a pattern
allowlist, not a guarantee. Treat .ops/runs/ as sensitive material.
"""

from __future__ import annotations

import re

_KEY_VALUE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key|access[_-]?key|auth)\b"
    r"""(\s*["']?\s*[:=]\s*)"""
    r"""(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|\S+)"""
)
_BEARER = re.compile(r"(?i)bearer\s+\S+")
_PRIVATE_KEY = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)
_AWS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")

_REDACTED = "***REDACTED***"


def redact(text: str, extra_secret_values: list[str] | None = None) -> str:
    """Scrub common secret shapes from text.

    `extra_secret_values` are literal values (e.g. resolved from the
    manifest's `secrets:` env-var list) replaced wherever they appear.
    """
    out = _PRIVATE_KEY.sub(_REDACTED, text)
    out = _KEY_VALUE.sub(lambda m: m.group(1) + m.group(2) + _REDACTED, out)
    out = _BEARER.sub("Bearer " + _REDACTED, out)
    out = _AWS_KEY.sub(_REDACTED, out)
    for value in extra_secret_values or []:
        if value:
            out = out.replace(value, _REDACTED)
    return out
