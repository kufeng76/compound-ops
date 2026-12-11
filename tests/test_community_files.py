"""Guards for the files a first-time contributor reads: the roadmap, the code
of conduct and the issue templates."""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
IN_GIT_CHECKOUT = (REPO / ".git").exists()
pytestmark = pytest.mark.skipif(
    not IN_GIT_CHECKOUT,
    reason="community files are not copied into the wheel-check directory",
)


def test_roadmap_explains_how_to_vote_and_lists_the_planned_items():
    text = (REPO / "ROADMAP.md").read_text(encoding="utf-8")
    for needle in ("labels/roadmap", "Kubernetes", "Windows", "Secret backends",
                   "Not planned", "good first issue"):
        assert needle in text, needle


def test_code_of_conduct_is_contributor_covenant_2_1_without_placeholders():
    text = (REPO / "CODE_OF_CONDUCT.md").read_text(encoding="utf-8")
    assert "Contributor Covenant Code of Conduct" in text
    assert "version 2.1" in text
    assert "INSERT" not in text
    reporting = next(line for line in text.splitlines()
                     if "may be reported to the community leaders" in line)
    assert "@" in reporting  # the enforcement contact is filled in


def test_issue_templates_do_not_hardcode_a_version():
    templates = REPO / ".github" / "ISSUE_TEMPLATE"
    files = sorted(templates.glob("*.yml")) + sorted(templates.glob("*.yaml"))
    assert files, "expected at least one issue template"
    offenders = [path.name for path in files
                 if re.search(r"\b\d+\.\d+\.\d+\b", path.read_text(encoding="utf-8"))]
    assert offenders == []
