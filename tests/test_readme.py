"""README guards.

The README is the landing page and the PyPI long description. These tests keep
its images and local links from rotting, and keep the demo GIF small enough
for the Claude plugin directory, which stops validating when a file in the
plugin folder — the repository root — reaches 5 MiB.
"""
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
README = REPO / "README.md"
RAW_BASE = "https://raw.githubusercontent.com/kufeng76/compound-ops/main/"
LINK = re.compile(r"\]\(([^)\s]+)")
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
MAX_GIF_BYTES = 4_500_000


def readme() -> str:
    return README.read_text(encoding="utf-8")


def local_targets(text: str) -> list[str]:
    """Link targets that name a file in this repository, as repository paths."""
    targets = []
    for target in LINK.findall(text):
        if target.startswith(RAW_BASE):
            targets.append(target[len(RAW_BASE):])
        elif not target.startswith(("http://", "https://", "mailto:")):
            targets.append(target.split("#", 1)[0])
    return targets


def test_images_in_the_readme_exist_in_the_repository():
    images = IMAGE.findall(readme())
    local = local_targets("\n".join(f"]({target})" for target in images))
    assert local, "the README should show the demo, from a file in this repository"
    missing = [target for target in local if not (REPO / target).exists()]
    assert not missing, missing


def test_demo_gif_stays_under_the_plugin_directory_file_limit():
    gif = REPO / "docs" / "assets" / "demo-c.gif"
    assert gif.is_file()
    assert gif.stat().st_size < MAX_GIF_BYTES


def test_local_links_in_the_readme_resolve():
    missing = [target for target in local_targets(readme())
               if not (REPO / target).exists()]
    assert not missing, missing


def test_readme_states_its_status_and_points_to_the_community_files():
    text = readme()
    for needle in ("## Proof from real projects", "## Status", "no external users",
                   "48 hours", "labels/adoption", "[ROADMAP.md](ROADMAP.md)",
                   "[CONTRIBUTING.md](CONTRIBUTING.md)"):
        assert needle in text, needle
