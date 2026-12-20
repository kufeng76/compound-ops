"""Release checks must gate the job holding the publishing credentials."""
import os
from pathlib import Path
import subprocess

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github/workflows"
pytestmark = pytest.mark.skipif(not WORKFLOWS.is_dir(), reason="source workflow checks")


def test_release_requires_ci_and_artifact_tests_before_publishing():
    ci = yaml.safe_load((WORKFLOWS / "ci.yml").read_text())
    release = yaml.safe_load((WORKFLOWS / "release.yml").read_text())
    # PyYAML reads the YAML 1.1 key 'on' as True.
    triggers = ci.get("on", ci.get(True))
    assert "workflow_call" in triggers
    assert "v*" in triggers["push"]["tags-ignore"]
    assert "**" in triggers["push"]["branches"]
    assert {"test", "lint", "secrets", "windows", "wheel"} <= ci["jobs"].keys()
    jobs = release["jobs"]
    assert jobs["ci"]["uses"] == "./.github/workflows/ci.yml"
    assert jobs["verify"]["needs"] == "build"
    publish = jobs["publish"]
    assert {"ci", "verify"} <= set(publish["needs"])
    assert publish["environment"] == "pypi"
    assert publish["permissions"]["id-token"] == "write"
    assert "if" not in publish
    assert release["permissions"] == {"contents": "read"}
    for name, job in jobs.items():
        if name != "publish":
            assert "write" not in job.get("permissions", {}).values()


def test_release_verifies_same_wheel_on_windows():
    verify = yaml.safe_load((WORKFLOWS / "release.yml").read_text())["jobs"]["verify"]
    matrix = verify["strategy"]["matrix"]
    assert {"os": "windows-latest", "python-version": "3.13"} in matrix["include"]
    steps = verify["steps"]
    assert any(step.get("uses", "").startswith("actions/download-artifact@")
               and step["with"]["name"] == "dist" for step in steps)
    windows, = [step for step in steps if step.get("if") == "runner.os == 'Windows'"]
    for text in ("*.whl", "RUNNER_TEMP", "test_windows_", "pytest", "pip check"):
        assert text in windows["run"]
    assert any(step.get("if") == "runner.os != 'Windows'" and "pytest" in step["run"]
               for step in steps)


def test_release_tag_mismatch_fails_before_build():
    steps = yaml.safe_load((WORKFLOWS / "release.yml").read_text())["jobs"]["build"]["steps"]
    guard, = [s for s in steps if "GITHUB_REF_NAME" in s.get("run", "")]
    assert steps.index(guard) < next(i for i, s in enumerate(steps)
                                    if "python -m build" in s.get("run", ""))
    for tag, expected in (("v1.2.3", 0), ("v1.2.4", 1), ("1.2.3", 1)):
        result = subprocess.run(["sh", "-c", guard["run"]],
                                env={**os.environ, "VERSION": "1.2.3", "GITHUB_REF_NAME": tag})
        assert result.returncode == expected
