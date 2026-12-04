"""Multi-project aggregated runs report: runs report --root
<dir> aggregates sibling projects — per-project rows plus the standard
global report; manifest-free like every runs command."""

import json
from datetime import datetime, timedelta
from pathlib import Path

import yaml

from test_runs_query import days_ago, iso, write_run


def _project(root: Path, name: str, *, declare_name=True):
    ops = root / name / ".ops"
    ops.mkdir(parents=True, exist_ok=True)
    if declare_name:
        (ops / "project-ops.yaml").write_text(
            f"project: {{name: {name}}}\n"
            "environments: {dev: {type: local}}\nservices: {}\n")
    return root / name


def _seed(runs_dir: Path, run_id: str, *, project="demo", task="deploy",
          status="successful", recalled=None, problems=None, when=1):
    write_run(runs_dir, run_id, project=project, task=task, status=status,
              recalled_experiences=recalled or [], problems=problems or [],
              started_at=iso(days_ago(when)),
              finished_at=iso(days_ago(when)))


class TestRunSummaryProject:
    def test_project_loaded_from_run_yaml(self, tmp_path):
        runs_dir = tmp_path / ".ops" / "runs"
        write_run(runs_dir, "run-a", project="proj-x")
        from compoundops.run.query import load_runs
        assert load_runs(tmp_path)[0].project == "proj-x"


class TestMultiReport:
    def _root(self, tmp_path):
        a = _project(tmp_path, "alpha")
        b = _project(tmp_path, "beta", declare_name=False)
        _seed(a / ".ops" / "runs", "run-a1", project="alpha", when=1)
        _seed(a / ".ops" / "runs", "run-a2", project="alpha", task="test",
              status="failed", when=2, problems=["test command failed (exit=1)"])
        _seed(a / ".ops" / "runs", "run-a3", project="alpha", status="blocked",
              when=1, problems=["blocked by failing high-severity preflight "
                                "check(s) from recalled experience"],
              recalled=["EXP-0001"])
        _seed(b / ".ops" / "runs", "run-b1", project="beta", when=1)
        return tmp_path

    def test_discover_and_rows(self, tmp_path):
        from compoundops.run.query import (
            build_multi_report, discover_project_runs,
        )
        now = datetime.now().astimezone()
        projects = discover_project_runs(self._root(tmp_path))
        # undeclared manifest name falls back to directory name
        assert set(projects) == {"alpha", "beta"}
        data = build_multi_report(projects, days=7, now=now)
        rows = {r["project"]: r for r in data["projects"]}
        assert rows["alpha"]["total"] == 3
        assert rows["alpha"]["success_rate"] == round(1 / 3, 2)
        assert rows["alpha"]["deploys"] == 2      # a1 + a3 (blocked deploy)
        assert rows["alpha"]["runs_with_recall"] == 1
        assert rows["alpha"]["preflight_blocks"] == 1
        assert rows["beta"]["total"] == 1
        g = data["global"]
        assert g["totals"]["total"] == 4
        assert all("project" in row for row in g["deploy_timeline"])

    def test_render_mentions_each_project(self, tmp_path):
        from compoundops.run.query import (
            build_multi_report, discover_project_runs, render_multi_report,
        )
        now = datetime.now().astimezone()
        projects = discover_project_runs(self._root(tmp_path))
        data = build_multi_report(projects, days=7, now=now)
        text = render_multi_report(data)
        assert "alpha" in text and "beta" in text
        assert "# Runs report" in text  # global section embedded


class TestMultiReportCLI:
    def test_root_flag_aggregates(self, tmp_path):
        import subprocess, sys, os
        a = _project(tmp_path, "alpha")
        _seed(a / ".ops" / "runs", "run-a1", project="alpha", when=1)
        b = _project(tmp_path, "beta")
        _seed(b / ".ops" / "runs", "run-b1", project="beta", task="test",
              status="failed", when=2, problems=["boom"])
        env = {**os.environ,
               "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        proc = subprocess.run(
            [sys.executable, "-m", "compoundops", "runs", "report",
             "--root", str(tmp_path), "--json"],
            capture_output=True, text=True, timeout=60, env=env)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        data = json.loads(proc.stdout)["data"]
        assert {r["project"] for r in data["projects"]} == {"alpha", "beta"}
        assert data["global"]["totals"]["total"] == 2

    def test_root_without_projects_exits_3(self, tmp_path):
        import subprocess, sys, os
        env = {**os.environ,
               "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        proc = subprocess.run(
            [sys.executable, "-m", "compoundops", "runs", "report",
             "--root", str(tmp_path), "--json"],
            capture_output=True, text=True, timeout=60, env=env)
        assert proc.returncode == 3

    def test_no_root_is_today_behavior(self, tmp_path):
        import subprocess, sys, os
        a = _project(tmp_path, "alpha")
        _seed(a / ".ops" / "runs", "run-a1", project="alpha", when=1)
        env = {**os.environ,
               "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        proc = subprocess.run(
            [sys.executable, "-m", "compoundops", "runs", "report"],
            cwd=a, capture_output=True, text=True, timeout=60, env=env)
        assert proc.returncode == 0
        assert "# Runs report" in proc.stdout
        assert "## Projects" not in proc.stdout  # single mode, no per-project block
