"""Hygiene guard for the published tree.

Two kinds of rules:

* credential shapes that must never be committed, wherever they come from;
* an optional LOCAL denylist — one marker per line in
  `.hygiene-denylist.txt` at the repo root (git-ignored). Use it for private
  identifiers you never want to see in the published tree; the file itself
  must never be committed (a test enforces that).

Never add private identifiers as literals to this file: it is published.
"""
import re
import subprocess
from pathlib import Path
from typing import Iterator

import pytest

REPO = Path(__file__).resolve().parents[1]
# The tracked-file scan only has meaning in a git checkout (an sdist ships
# tests/ but no .git).
IN_GIT_CHECKOUT = (REPO / ".git").exists()
DENYLIST_NAME = ".hygiene-denylist.txt"
DENYLIST = REPO / DENYLIST_NAME

# Real-length token shapes (synthetic fixtures in the test suite are shorter
# or assembled at runtime, so they never match).
CREDENTIAL_PATTERNS = tuple(re.compile(p) for p in (
    r"\bglp(?:at|tt)-[A-Za-z0-9_-]{20,}",   # GitLab token
    r"\bgh[pousr]_[A-Za-z0-9]{36}",          # classic GitHub token
    r"\bgithub_pat_[A-Za-z0-9_]{60,}",       # fine-grained GitHub token
))


def local_markers(path: Path = DENYLIST) -> list[str]:
    """Lower-cased markers from the optional local denylist."""
    if not path.is_file():
        return []
    lines = path.read_text(encoding="utf-8").splitlines()
    return sorted({line.strip().lower() for line in lines
                   if line.strip() and not line.startswith("#")})


def markers_in(text: str, local: list[str]) -> list[str]:
    hits = [p.pattern for p in CREDENTIAL_PATTERNS if p.search(text)]
    lowered = text.lower()
    hits += [m for m in local if m in lowered]
    return hits


def iter_tracked_files() -> Iterator[Path]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=REPO, capture_output=True, text=True,
        check=True).stdout
    for line in out.splitlines():
        p = REPO / line
        if p.is_file():
            yield p


def test_credential_shapes_are_detected():
    gitlab = "glp" + "at-" + "A1b2C3d4E5" * 2
    github_classic = "gh" + "p_" + "A1b2C3d4" * 5
    github_fine = "github" + "_pat_" + "A1b2C3d4E5f6" * 6
    for token in (gitlab, github_classic, github_fine):
        assert markers_in(f"oops pasted {token}", []), token
    # short synthetic fixtures must not trip the shape rules
    assert markers_in("glpat-AbCdEfGh1234567890 token", []) == []


def test_local_denylist_markers_are_detected(tmp_path):
    deny = tmp_path / "deny.txt"
    deny.write_text("# comment\n\nSecret-Project\n\n", encoding="utf-8")
    local = local_markers(deny)
    assert local == ["secret-project"]
    assert markers_in("mentions SECRET-project here", local) == ["secret-project"]
    assert markers_in("clean text", local) == []


def test_missing_denylist_means_no_local_rules(tmp_path):
    assert local_markers(tmp_path / "absent.txt") == []


def test_denylist_file_is_never_tracked():
    if not IN_GIT_CHECKOUT:
        pytest.skip("not a git checkout (e.g. an sdist): nothing to guard")
    tracked = subprocess.run(
        ["git", "ls-files", "--error-unmatch", DENYLIST_NAME], cwd=REPO,
        capture_output=True, text=True)
    assert tracked.returncode != 0, f"{DENYLIST_NAME} must not be committed"
    assert DENYLIST_NAME in (REPO / ".gitignore").read_text(encoding="utf-8")


def test_published_tree_is_clean():
    if not IN_GIT_CHECKOUT:
        pytest.skip("not a git checkout (e.g. an sdist): nothing to guard")
    local = local_markers()
    offenders: dict[str, list[str]] = {}
    for path in iter_tracked_files():
        if path == Path(__file__):
            continue  # this file holds the patterns themselves
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, ValueError):
            continue  # binary/artifact files are out of scope
        hits = markers_in(text, local)
        if hits:
            offenders[str(path.relative_to(REPO))] = hits
    assert not offenders, f"hygiene violations: {offenders!r}"


def test_license_metadata():
    license_text = (REPO / "LICENSE").read_text(encoding="utf-8")
    assert "Apache License" in license_text
    assert "Version 2.0, January 2004" in license_text
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert 'license = { text = "Apache-2.0" }' in pyproject


@pytest.mark.skipif(not IN_GIT_CHECKOUT, reason="needs the checkout ignore rules")
def test_live_approval_records_stay_local():
    for folder in (".ops/approvals", "sample/.ops/approvals"):
        for name in ("ledger.jsonl", ".ledger.guard"):
            subprocess.run(["git", "check-ignore", "--no-index", "-q", f"{folder}/{name}"],
                           check=True, cwd=REPO)
