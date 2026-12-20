"""README guards.

The README is the landing page and the PyPI long description. These tests keep
its images and local links from rotting, keep the demo GIF small enough for
the Claude plugin directory, which stops validating when a file in the
plugin folder — the repository root — reaches 5 MiB, and keep the Status
section's release series in step with the package version.
"""
import re
import shutil
import subprocess
import sys
import zipfile
from email.parser import BytesParser
from urllib.parse import unquote, urljoin, urlsplit
from pathlib import Path

import pytest

import compoundops

REPO = Path(__file__).resolve().parents[1]
IN_GIT_CHECKOUT = (REPO / ".git").exists()
NEEDS_GIT = pytest.mark.skipif(
    not IN_GIT_CHECKOUT,
    reason="README.md is not copied into the wheel-check directory",
)
README = REPO / "README.md"
GITHUB = "https://github.com/kufeng76/compound-ops/"
BLOB = GITHUB + "blob/main/"
TREE = GITHUB + "tree/main/"
PYPI = "https://pypi.org/project/CumulOps/"
RAW_BASE = "https://raw.githubusercontent.com/kufeng76/compound-ops/main/"
LINK = re.compile(r"\]\(([^)\s]+)")
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)\s]+)\)")
MAX_GIF_BYTES = 4_500_000


def readme() -> str:
    return README.read_text(encoding="utf-8")


def _local_target(target: str) -> str | None:
    """Return the repository-relative path for a local/raw target, or None."""
    if target.startswith((RAW_BASE, BLOB, TREE)):
        path = unquote(urlsplit(target).path.split("/main/", 1)[1])
    elif target.startswith(("http://", "https://", "mailto:")):
        return None
    else:
        path = target
    path = path.split("#", 1)[0].split("?", 1)[0]
    return path or None


def local_targets(text: str) -> list[str]:
    """Link targets that name a file in this repository, as repository paths."""
    return [path for target in LINK.findall(text) if (path := _local_target(target))]


@NEEDS_GIT
def test_images_in_the_readme_exist_in_the_repository():
    local = [path for target in IMAGE.findall(readme()) if (path := _local_target(target))]
    assert local, "the README should show the demo, from a file in this repository"
    missing = [target for target in local if not (REPO / target).exists()]
    assert not missing, missing


def test_demo_gif_stays_under_the_plugin_directory_file_limit():
    gif = REPO / "docs" / "assets" / "demo-c.gif"
    assert gif.is_file()
    assert gif.stat().st_size < MAX_GIF_BYTES


@NEEDS_GIT
def test_local_links_in_the_readme_resolve():
    missing = [target for target in local_targets(readme())
               if not (REPO / target).exists()]
    assert not missing, missing


@NEEDS_GIT
def test_readme_states_its_status_and_points_to_the_community_files():
    text = readme()
    for needle in ("## Proof from real projects", "## Status", "independent",
                   "48 hours", "labels/adoption", f"[ROADMAP.md]({BLOB}ROADMAP.md)",
                   f"[CONTRIBUTING.md]({BLOB}CONTRIBUTING.md)"):
        assert needle in text, needle


@NEEDS_GIT
def test_readme_status_section_tracks_the_release_series():
    """Issue 27: the Status section used to stay on the previous release
    series after a version bump. Major and minor only, so a patch release
    passes unchanged; versions elsewhere in the README are not checked."""
    text = readme()
    assert "## Status" in text
    section = text.split("## Status", 1)[1].split("\n## ", 1)[0]
    series = re.findall(r"Version (\d+\.\d+)\.x", section)
    expected = ".".join(compoundops.__version__.split(".")[:2])
    assert series == [expected], (
        f"Status section names {series}, the package is {compoundops.__version__}")


def check_published_links(description):
    for target in LINK.findall(description):
        url = urljoin(PYPI, target)
        if urlsplit(url).hostname == "pypi.org":
            assert url == PYPI, url
        path = _local_target(url)
        if path:
            local = REPO / path
            assert local.resolve().is_relative_to(REPO)
            assert (local.is_dir() if url.startswith(TREE) else local.is_file()), url
            anchor = urlsplit(url).fragment
            if anchor:
                headings = re.findall(r"^#+ (.+)$", local.read_text(encoding="utf-8"), re.M)
                assert anchor in [h.lower().replace(" ", "-") for h in headings], url


@pytest.mark.parametrize("broken", ["docs/quickstart.md", BLOB + "docs/missing.md",
                                    TREE + "LICENSE", BLOB + "docs/architecture.md#missing"])
@NEEDS_GIT
def test_rejects_broken_published_links(broken):
    with pytest.raises(AssertionError):
        check_published_links(f"[guide]({broken})")


@NEEDS_GIT
def test_wheel_description_resolves_from_pypi(tmp_path):
    # Build offline from a clean copy, without writing egg-info to the checkout.
    for name in ("pyproject.toml", "README.md", "LICENSE"):
        shutil.copy(REPO / name, tmp_path)
    shutil.copytree(REPO / "src/compoundops", tmp_path / "src/compoundops")
    subprocess.run([sys.executable, "-c",
                    "from setuptools.build_meta import build_wheel; build_wheel('.')"],
                   cwd=tmp_path, check=True)
    wheel, = tmp_path.glob("*.whl")
    with zipfile.ZipFile(wheel) as z:
        meta, = [n for n in z.namelist() if n.endswith(".dist-info/METADATA")]
        message = BytesParser().parsebytes(z.read(meta))
        from compoundops.manifest.template import TEMPLATE_NAMES, TEMPLATE_WRAPPERS
        paths = ["demo.py", "manifest/scaffold.py", "cli/main.py", "skill/SKILL.md",
                 "skill/references/safety.md", "skill/references/workflows.md"]
        paths += [f"manifest/templates/{name}.yaml" for name in TEMPLATE_NAMES]
        paths += [f"manifest/templates/wrappers/{name}.sh"
                  for names in TEMPLATE_WRAPPERS.values() for name in names]
        for path in paths:
            assert z.read("compoundops/" + path) == (REPO / "src/compoundops" / path).read_bytes()
        entry, = [n for n in z.namelist() if n.endswith(".dist-info/entry_points.txt")]
        assert b"compoundops = compoundops.cli.main:main" in z.read(entry)
        assert not any(n.startswith(("examples/", "tests/", "notes/")) for n in z.namelist())
    description = message.get_payload(decode=True).decode("utf-8")
    assert description == readme()
    first = re.search(r"```sh\n(.*?)```", description, re.S).group(1).splitlines()
    assert first == ["python -m pip install cumulops", "compoundops --version",
                     "compoundops --help", "compoundops init --help"]
    urls = dict(line.split(", ", 1) for line in message.get_all("Project-URL"))
    assert urls["Documentation"] == BLOB + "docs/quickstart.md"
    for url in urls.values():
        assert url.startswith(GITHUB.rstrip("/"))
        check_published_links(f"[project]({url})")
    check_published_links(description)
    assert {"docs/quickstart.md", "docs/quickstart-zh.md", "LICENSE", "SECURITY.md",
            "CONTRIBUTING.md", "examples/image-search/demos/run-demo-c.sh",
            "docs/assets/demo-c.gif"} <= set(local_targets(description))
    assert "reviewed preflight checks" in message["Summary"]


@NEEDS_GIT
def test_roadmap_now_is_version_free():
    roadmap = (REPO / "ROADMAP.md").read_text(encoding="utf-8")
    assert not re.search(r"^## Now.*\d+\.\d+", roadmap, re.M)
    assert "shipped in 0.21.0" in roadmap


@NEEDS_GIT
def test_landing_page_paths_and_case_evidence():
    text = readme()
    assert text.index("docs/quickstart-zh.md") < text.index("demo-c.gif")
    assert text.index("demo-c.gif") < text.index("git clone")
    assert "0 new deploy script calls" in text
    assert "any project" in text and "--branch v0.22.2" in text
    assert "docs/experience-loop.md" in local_targets(text.split("demo-c.gif")[0])
    assert TREE + "docs/benchmarks/" in text
    case = (REPO / "docs/benchmarks/README.md").read_text(encoding="utf-8")
    assert all(term in case for term in ("2 candidates", "15 runs", "1 preflight block",
                                        "preflight_checks:", "test -f state/cann-env"))


@NEEDS_GIT
def test_first_use_feedback_is_optional_and_manual():
    text = readme()
    assert "Two tasks" in text and "双语试用卡" in text
    assert "docs/trial.md" in local_targets(text)
    assert "candidate only" not in text and "local candidate wheel" not in text
    assert "compoundops demo" in text.split("git clone", 1)[0]
    for phrase in ("test --approve", "two_person_approval", "skill-check"):
        assert phrase in text
    for doc in ("quickstart.md", "quickstart-zh.md"):
        assert "](trial.md)" in (REPO / "docs" / doc).read_text(encoding="utf-8")
    assert text.index("Reply manually") < text.index("compoundops feedback")
    for term in ("directory name", "Python", "immediately", "use_gh", "outbox"):
        assert term in text.split("## Feedback", 1)[1]
    trial = (REPO / "docs/trial.md").read_text(encoding="utf-8")
    assert compoundops.__version__ in trial and "local candidate" not in trial
    for phrase in ("第二次为什么", "仅预览", "Why", "preview", "credentials", "自愿"):
        assert phrase in trial
    assert "delta=" not in trial and "EXP-0001" not in trial
