"""Audit report export: runs audit — the compliance view over
apply-mode runs: who/when/env/task, approver chain, safety baseline,
evidence pointers. Manifest-free like every runs command."""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from test_runs_query import days_ago, iso, write_run

REPO = Path(__file__).resolve().parents[1]


def _apply_run(runs_dir, run_id, *, project="proj-a", actor="ops1",
               env="prod", task="deploy",
               status="successful", approvals=None, baseline="2026-10-22-01",
               artifacts=("deploy-output.txt",), when=1):
    (runs_dir / run_id / "evidence").mkdir(parents=True, exist_ok=True)
    for name in artifacts:
        (runs_dir / run_id / "evidence" / name).write_text("x\n")
    write_run(runs_dir, run_id, project=project, task=task, actor=actor,
              environment=env, mode="apply", status=status,
              approvals=approvals or [],
              safety_baseline=baseline, artifacts=list(artifacts),
              started_at=iso(days_ago(when)), finished_at=iso(days_ago(when)))


class TestAuditBuild:
    def _runs(self, tmp_path):
        runs_dir = tmp_path / ".ops" / "runs"
        _apply_run(runs_dir, "run-ok",
                   approvals=[{"digest": "ab0067024eef48c8", "actor": "alice",
                               "at": "2026-10-22T09:00:00+08:00"}])
        _apply_run(runs_dir, "run-bad", actor="ops2", env="test",
                   status="failed", baseline=None, when=3)
        write_run(runs_dir, "run-read", project="proj-a", task="inspect",
                  mode="read", started_at=iso(days_ago(1)),
                  finished_at=iso(days_ago(1)))
        from compoundops.run.query import load_runs
        return load_runs(tmp_path)

    def test_summary_fields_loaded(self, tmp_path):
        rows = {r.id: r for r in self._runs(tmp_path)}
        assert rows["run-ok"].approvals[0]["actor"] == "alice"
        assert rows["run-ok"].safety_baseline == "2026-10-22-01"

    def test_build_audit_apply_only_with_chain(self, tmp_path):
        from compoundops.run.query import build_audit
        now = datetime.now().astimezone()
        data = build_audit(self._runs(tmp_path), days=30, now=now)
        ids = [r["id"] for r in data["runs"]]
        assert "run-ok" in ids and "run-read" not in ids  # apply only
        row = next(r for r in data["runs"] if r["id"] == "run-ok")
        assert row["approvals"][0]["actor"] == "alice"
        assert row["safety_baseline"] == "2026-10-22-01"
        assert row["evidence_files"] == 1
        assert data["summary"]["approvals_by_actor"] == {"alice": 1}

    def test_render_shows_chain_and_baseline(self, tmp_path):
        from compoundops.run.query import build_audit, render_audit
        now = datetime.now().astimezone()
        text = render_audit(build_audit(self._runs(tmp_path), days=30, now=now))
        assert "alice" in text and "2026-10-22-01" in text
        assert "run-ok" in text

    def test_render_lists_distinct_actors(self, tmp_path):
        # Pins the "distinct actors" line: it once used an f-string form that
        # only Python >= 3.12 parses, while the package supports >= 3.10.
        from compoundops.run.query import build_audit, render_audit
        now = datetime.now().astimezone()
        text = render_audit(build_audit(self._runs(tmp_path), days=30, now=now))
        assert "- distinct actors: ops1, ops2" in text

    def test_render_skips_blank_problems(self, tmp_path):
        from compoundops.run.query import build_audit, load_runs, render_audit
        now = datetime.now().astimezone()
        write_run(tmp_path / ".ops" / "runs", "run-blank", mode="apply",
                  status="failed",
                  problems=["", "   ", "\ndisk full\nmore detail",
                            "second", "third", "fourth"])
        text = render_audit(build_audit(load_runs(tmp_path), days=30, now=now))
        assert "    ! disk full" in text
        assert "    ! second" in text and "    ! third" in text
        assert "fourth" not in text  # three-problem limit kept
        assert "    ! \n" not in text

    def test_render_blank_only_problems_no_warning_lines(self, tmp_path):
        from compoundops.run.query import build_audit, load_runs, render_audit
        now = datetime.now().astimezone()
        write_run(tmp_path / ".ops" / "runs", "run-blank-only", mode="apply",
                  status="failed", problems=["", "   "])
        text = render_audit(build_audit(load_runs(tmp_path), days=30, now=now))
        assert "run-blank-only" in text
        assert "evidence:" in text
        assert "    !" not in text

    def test_render_distinct_actors_dash_when_unknown(self, tmp_path):
        from compoundops.run.query import build_audit, load_runs, render_audit
        now = datetime.now().astimezone()
        _apply_run(tmp_path / ".ops" / "runs", "run-x", actor="")
        text = render_audit(build_audit(load_runs(tmp_path), days=30, now=now))
        assert "- distinct actors: -" in text


class TestAuditCLI:
    def _project(self, tmp_path, name="proj-a", *, when=1):
        ops = tmp_path / name / ".ops"
        ops.mkdir(parents=True)
        _apply_run(ops / "runs", "run-x", project=name, when=when)
        return tmp_path / name

    def _cli(self, args, cwd):
        env = {**os.environ, "PYTHONPATH": str(REPO / "src")}
        return subprocess.run(
            [sys.executable, "-m", "compoundops", *args],
            cwd=cwd, capture_output=True, text=True, timeout=60, env=env)

    def test_json_shape_and_filters(self, tmp_path):
        proj = self._project(tmp_path)
        proc = self._cli(["runs", "audit", "--json"], proj)
        assert proc.returncode == 0, proc.stdout + proc.stderr
        data = json.loads(proc.stdout)["data"]
        assert [r["id"] for r in data["runs"]] == ["run-x"]
        proc2 = self._cli(["runs", "audit", "--env", "nowhere", "--json"], proj)
        assert json.loads(proc2.stdout)["data"]["runs"] == []

    def test_all_modes_includes_read_runs(self, tmp_path):
        proj = self._project(tmp_path)
        runs_dir = proj / ".ops" / "runs"
        write_run(runs_dir, "run-read", project="proj-a", task="inspect",
                  mode="read", started_at=iso(days_ago(1)),
                  finished_at=iso(days_ago(1)))
        proc = self._cli(["runs", "audit", "--all-modes", "--json"], proj)
        ids = {r["id"] for r in json.loads(proc.stdout)["data"]["runs"]}
        assert ids == {"run-x", "run-read"}

    def test_root_audit_orders_runs_newest_first_in_text_and_json(self, tmp_path):
        self._project(tmp_path, "alpha", when=2)
        self._project(tmp_path, "beta", when=1)

        json_proc = self._cli(
            ["runs", "audit", "--root", str(tmp_path), "--all", "--json"],
            tmp_path,
        )
        assert json_proc.returncode == 0, json_proc.stdout + json_proc.stderr

        rows = json.loads(json_proc.stdout)["data"]["runs"]
        assert [row["project"] for row in rows] == ["beta", "alpha"]

        text_proc = self._cli(
            ["runs", "audit", "--root", str(tmp_path), "--all"],
            tmp_path,
        )
        assert text_proc.returncode == 0, text_proc.stdout + text_proc.stderr

        assert text_proc.stdout.index("run-x  beta/") < (
            text_proc.stdout.index("run-x  alpha/")
        )

    def test_root_aggregates_projects(self, tmp_path):
        self._project(tmp_path, "alpha")
        self._project(tmp_path, "beta")
        proc = self._cli(["runs", "audit", "--root", str(tmp_path), "--json"],
                         tmp_path)
        data = json.loads(proc.stdout)["data"]
        assert len(data["runs"]) == 2
        assert {r["project"] for r in data["runs"]} == {"alpha", "beta"}
