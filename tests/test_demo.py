"""Installed demo and original Demo C must tell the same story."""
import json
import os
import shlex
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

from compoundops.cli.main import main
from test_demo_examples import copy_example, EXAMPLE, run_demo


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None
            for p in root.rglob("*")}


def test_demo_isolated_twice(tmp_path):
    cwd = tmp_path / "existing project"
    home = tmp_path / "real home"
    scratch = tmp_path / "temp dir"
    scratch.mkdir()
    for f in (cwd / ".ops/project-ops.yaml", home / "knowledge/experiences/EXP-0001.md",
              home / "feedback.yaml", home / "shared/EXP-0001.md", cwd / "deploy.sh"):
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("private sentinel")
    trap = cwd / "compoundops"
    trap.write_text(f"#!/bin/sh\n: > {shlex.quote(str(cwd / 'touched'))}\n")
    trap.chmod(0o755)
    env = dict(HOME=str(home), TMPDIR=str(scratch), PATH=str(cwd),
               COMPOUNDOPS=str(trap), COMPOUNDOPS_HOME=str(home),
               COMPOUNDOPS_ORG_EXPERIENCES=str(home),
               PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    before = snapshot(tmp_path)
    for _ in range(2):
        result = subprocess.run([sys.executable, "-m", "compoundops", "demo"], cwd=cwd,
                                env=env, capture_output=True, text=True, timeout=60)
        assert result.returncode == 0, result.stdout + result.stderr
        assert snapshot(tmp_path) == before
        assert "private sentinel" not in result.stdout and str(tmp_path) not in result.stdout
        assert "simulated human review" in result.stdout
        assert "candidate" in result.stdout and "verified" in result.stdout
        assert "api=READY frontend=READY vector-search=FAILED" in result.stdout
        assert "libascendcl.so" in result.stdout
        assert "2 -> 2 (delta=0)" in result.stdout and "2 -> 3 (delta=1)" in result.stdout


@pytest.mark.parametrize("original", [False, True])
def test_demo_c_contract(tmp_path, original, monkeypatch):
    from compoundops import demo
    root = tmp_path / "simulation"
    if original:
        copy_example(EXAMPLE, root)
        monkeypatch.setenv("COMPOUNDOPS_HOME", str(tmp_path / "home"))
        monkeypatch.delenv("COMPOUNDOPS_ORG_EXPERIENCES", raising=False)
        assert run_demo(root, "demo-c").returncode == 0
    else:
        root.mkdir()
        demo._simulate(root)
    runs = root / ".ops/runs"
    records = [yaml.safe_load(p.read_text()) for p in runs.glob("*/run.yaml")]
    deploys = [r for r in records if r["task"] == "deploy"]
    assert sorted(r["status"] for r in deploys) == ["blocked", "failed", "successful", "successful"]
    blocked, = [r for r in deploys if r["status"] == "blocked"]
    assert "EXP-0001" in blocked["recalled_experiences"]
    assert not any(step["name"] == "execute" for step in blocked["steps"])
    assert "test -f state/cann-env" in (runs / blocked["id"] / "commands.log").read_text()
    assert len((root / "logs/deploy.log").read_text().splitlines()) == 3
    for r in deploys:
        if r["status"] == "successful":
            health = json.loads((runs / r["id"] / "evidence/post-deploy-health.json").read_text())
            assert health["overall"] == "READY" and len(health["services"]) == 3
    exp = root / ".ops/knowledge/experiences/EXP-0001.md"
    lesson = yaml.safe_load(exp.read_text().split("---", 2)[1])
    assert lesson["status"] == "verified" and lesson["severity"] == "high"
    assert lesson["source_run"] in [r["id"] for r in records if r["task"] == "diagnose"]


@pytest.mark.parametrize("fault", ["ineffective", "extra_call", "last_failure", "missing_probe",
                                   "interrupt", "exception"])
def test_no_false_success_or_leftovers(tmp_path, monkeypatch, capsys, fault):
    from compoundops import demo
    monkeypatch.setattr(demo.tempfile, "tempdir", str(tmp_path))
    original = demo._cli
    attempts = 0

    def inject(root, *args):
        nonlocal attempts
        if fault == "interrupt":
            raise KeyboardInterrupt
        if fault == "exception":
            raise OSError("unavailable")
        if args[0] == "deploy":
            attempts += 1
            if attempts == 3 and fault == "ineffective":
                (root / "state/cann-env").touch()
            if attempts == 3 and fault == "extra_call":
                with (root / "logs/deploy.log").open("a") as f:
                    f.write("extra\n")
            if attempts == 4 and fault == "last_failure":
                (root / "deploy.sh").write_text("echo attempt >> logs/deploy.log\nexit 1\n")
        code, doc = original(root, *args)
        if attempts == 4 and fault == "missing_probe":
            doc["data"]["health"]["services"].pop()
        return code, doc

    monkeypatch.setattr(demo, "_cli", inject)
    assert main(["demo"]) != 0
    assert not list(tmp_path.iterdir())
    assert "Demo C complete" not in capsys.readouterr().out


def test_demo_rejects_project_input(tmp_path):
    with pytest.raises(SystemExit) as err:
        main(["demo", "--project-dir", str(tmp_path)])
    assert err.value.code == 2


def test_demo_respects_explicit_deny_policy(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    Path("policy.yaml").write_text("deny: ['sh deploy.sh']\n")
    monkeypatch.setenv("COMPOUNDOPS_SAFETY_BASELINE", "policy.yaml")
    assert main(["demo"]) != 0
    assert "delta=1" not in capsys.readouterr().out


def test_no_windows_shell_fallback(monkeypatch, capsys):
    from compoundops import demo
    monkeypatch.setattr(demo, "os", type("Windows", (), {"name": "nt"}))
    assert main(["demo"]) == 3
    assert "PowerShell" in capsys.readouterr().err


def test_final_deploy_cannot_reuse_earlier_ready_markers(monkeypatch, capsys):
    from compoundops import demo
    original = demo._cli

    def incomplete_repair(root, *args):
        if (args[0] == "deploy" and (root / "state/cann-env").exists()
                and (root / "logs/deploy.log").read_text().count("deploy") == 2):
            (root / "deploy.sh").write_text("echo deploy >> logs/deploy.log\n")
        return original(root, *args)

    monkeypatch.setattr(demo, "_cli", incomplete_repair)
    assert main(["demo"]) != 0
    assert "Demo C complete" not in capsys.readouterr().out


@pytest.mark.skipif(os.name != "posix", reason="POSIX demo")
def test_terminate_cleans_up_demo(tmp_path):
    import time
    scratch = tmp_path / "tmp"
    scratch.mkdir()
    env = dict(HOME=str(tmp_path), TMPDIR=str(scratch), PATH="/bin",
               PYTHONPATH=str(Path(__file__).resolve().parents[1] / "src"))
    with subprocess.Popen([sys.executable, "-m", "compoundops", "demo"],
                          cwd=tmp_path, env=env) as proc:
        deadline = time.monotonic() + 10
        while not list(scratch.glob("compoundops-demo-*/deploy.sh")):
            assert proc.poll() is None and time.monotonic() < deadline
            time.sleep(0.01)
        proc.terminate()
        assert proc.wait(timeout=10) != 0
    assert not list(scratch.iterdir())
