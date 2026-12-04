"""Phase 5 demo tests: the three image-search demo scenarios must run clean
from a fresh checkout of the example project."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from compoundops.manifest.loader import load_manifest

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = REPO_ROOT / "examples" / "image-search"


def run_demo(name: str) -> subprocess.CompletedProcess:
    # PYTHONPATH must be absolute: demo scripts cd into the example directory
    env = {**os.environ, "PYTHONPATH": str(REPO_ROOT / "src")}
    env["COMPOUNDOPS"] = f"{sys.executable} -m compoundops"
    return subprocess.run(
        ["sh", str(EXAMPLE / "demos" / f"run-{name}.sh")],
        cwd=EXAMPLE, env=env, capture_output=True, text=True, timeout=300,
    )


class TestExampleProject:
    def test_example_manifest_loads(self):
        m = load_manifest(EXAMPLE)
        assert m.project.name == "image-search"
        assert set(m.services) == {"api", "vector-search", "frontend"}
        assert [d.name for d in m.dependencies] == ["mysql", "redis", "kafka"]


class TestDemoA:
    """Deploy: test -> plan -> deploy -> health -> verify, plus prod gate."""

    def test_runs_clean_and_deploys(self):
        proc = run_demo("demo-a")
        assert proc.returncode == 0, proc.stdout + proc.stderr
        out = proc.stdout
        assert "deployed" in out
        assert "READY" in out
        assert (EXAMPLE / "state" / "deployed-version").exists()
        # prod gate was demonstrated: blocked without --approve
        assert "blocked" in out.lower()


class TestDemoB:
    """Diagnose: fabricated fault -> evidence bundle identifies it."""

    def test_runs_clean_and_finds_fault(self):
        proc = run_demo("demo-b")
        assert proc.returncode == 0, proc.stdout + proc.stderr
        out = proc.stdout
        assert "failing signal" in out
        assert "port" in out  # the fabricated port-conflict evidence surfaced


class TestLauncherResolution:
    def test_falls_back_to_python_module_when_not_on_path(self, tmp_path):
        """No $COMPOUNDOPS and no compoundops on PATH: the demos must still
        run through `python3 -m compoundops` (pip --user / venv installs are
        often not on PATH)."""
        bin_dir = tmp_path / "bin"
        bin_dir.mkdir()
        # a wrapper (not a symlink: venv detection follows argv[0]) that puts
        # ONLY a python3 on PATH — no compoundops launcher anywhere
        python3 = bin_dir / "python3"
        python3.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
        python3.chmod(0o755)
        env = {
            "PATH": f"{bin_dir}:/usr/bin:/bin",
            "HOME": str(tmp_path),
            "PYTHONPATH": str(REPO_ROOT / "src"),
        }
        proc = subprocess.run(
            ["sh", str(EXAMPLE / "demos" / "run-demo-c.sh")],
            cwd=EXAMPLE, env=env, capture_output=True, text=True, timeout=300)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "EXP-0001" in proc.stdout


class TestDemoC:
    """Experience reuse: incident -> learn -> verify -> next deploy blocked
    by the experience's preflight check, then succeeds after fixing."""

    def test_runs_clean_and_blocks_second_deploy(self):
        proc = run_demo("demo-c")
        assert proc.returncode == 0, proc.stdout + proc.stderr
        out = proc.stdout
        assert "EXP-0001" in out
        assert "preflight" in out
        # the experience blocked the risky deploy, then the fixed one landed
        assert "blocked" in out.lower()
        assert "deployed" in out
        verified = (EXAMPLE / ".ops" / "knowledge" / "experiences" / "EXP-0001.md").read_text()
        assert "status: verified" in verified
        assert "preflight_checks" in verified

    def test_ends_with_a_healthy_service_report(self):
        # Demo C starts from a reset machine; the simulated middleware must
        # be up before the first deploy, so the health check inside the
        # demo reports READY instead of DEGRADED on missing dependencies.
        proc = run_demo("demo-c")
        assert proc.returncode == 0, proc.stdout + proc.stderr
        assert "health image-search/test: READY" in proc.stdout
        assert "dependency" not in proc.stdout
