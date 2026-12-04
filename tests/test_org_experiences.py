"""Org-level experience library: $COMPOUNDOPS_ORG_EXPERIENCES
with shared/ + teams/<team>/ layout, blended into recall with provenance
and project-first tie-breaking."""

from pathlib import Path

import pytest

from compoundops.experience.recall import RecallQuery, recall
from compoundops.experience.store import ExperienceStore

EXP_TEMPLATE = """---
id: EXP-{n}
title: {title}
task: {task}
components: [{components}]
environments: [{envs}]
symptoms: []
tags: []
severity: {severity}
root_cause: rc
resolution: res
verification: []
prevention: []
preflight_checks: []
status: verified
created: 2026-10-22
updated: 2026-10-22
verified_at: 2026-10-22
{extra}---

body of {title}
"""


def _write_exp(directory: Path, n: str, *, title, task="deploy",
               components="api", envs="prod", severity="high",
               source_project=None):
    directory.mkdir(parents=True, exist_ok=True)
    extra = ""
    if source_project:
        extra = f"source_project: {source_project}\n"
    (directory / f"EXP-{n}.md").write_text(
        EXP_TEMPLATE.format(n=n, title=title, task=task, components=components,
                            envs=envs, severity=severity, extra=extra))


def _project(tmp_path: Path, *, team=None) -> Path:
    ops = tmp_path / "proj" / ".ops"
    ops.mkdir(parents=True, exist_ok=True)
    team_line = f"  team: {team}\n" if team else ""
    (ops / "project-ops.yaml").write_text(
        "project:\n  name: proj-a\n" + team_line +
        "environments: {dev: {type: local}}\nservices: {}\n")
    return tmp_path / "proj"


class TestOrgLibraryLoading:
    def test_shared_and_own_team_loaded_other_teams_excluded(
            self, tmp_path, monkeypatch):
        org = tmp_path / "org"
        _write_exp(org / "shared", "9001", title="org shared lesson")
        _write_exp(org / "teams" / "reid", "9002", title="reid team lesson",
                   source_project="proj-old")
        _write_exp(org / "teams" / "crm", "9003", title="crm team lesson")
        monkeypatch.setenv("COMPOUNDOPS_ORG_EXPERIENCES", str(org))
        _write_exp(tmp_path / "proj" / ".ops" / "knowledge" / "experiences",
                   "0001", title="project lesson")

        store = ExperienceStore.load(_project(tmp_path, team="reid"))
        titles = {e.title: e for e in store.experiences}
        assert "org shared lesson" in titles
        assert "reid team lesson" in titles
        assert "crm team lesson" not in titles
        assert titles["org shared lesson"].scope == "org-shared"
        assert titles["reid team lesson"].scope == "org-team"
        assert titles["reid team lesson"].source_project == "proj-old"
        assert titles["project lesson"].scope == "project"

    def test_feature_off_without_env_var(self, tmp_path, monkeypatch):
        monkeypatch.delenv("COMPOUNDOPS_ORG_EXPERIENCES", raising=False)
        org = tmp_path / "org"
        _write_exp(org / "shared", "9001", title="org shared lesson")
        store = ExperienceStore.load(_project(tmp_path, team="reid"))
        assert store.experiences == []

    def test_project_wins_id_collision_and_loser_recorded(
            self, tmp_path, monkeypatch):
        org = tmp_path / "org"
        _write_exp(org / "shared", "0001", title="org intruder")
        monkeypatch.setenv("COMPOUNDOPS_ORG_EXPERIENCES", str(org))
        _write_exp(tmp_path / "proj" / ".ops" / "knowledge" / "experiences",
                   "0001", title="project lesson")
        store = ExperienceStore.load(_project(tmp_path))
        titles = [e.title for e in store.experiences]
        assert titles == ["project lesson"]
        assert any("duplicate id" in e for e in store.errors)


class TestRecallBlending:
    def _loaded(self, tmp_path, monkeypatch, org_team=None):
        org = tmp_path / "org"
        _write_exp(org / "shared", "9001", title="org twin",
                   components="api")
        _write_exp(tmp_path / "proj" / ".ops" / "knowledge" / "experiences",
                   "0002", title="project twin", components="api")
        monkeypatch.setenv("COMPOUNDOPS_ORG_EXPERIENCES", str(org))
        return ExperienceStore.load(_project(tmp_path, team=org_team))

    def test_project_first_on_tie(self, tmp_path, monkeypatch):
        store = self._loaded(tmp_path, monkeypatch)
        hits = recall(store, RecallQuery(task="deploy", components=["api"],
                                         environment="prod"))
        assert hits[0].experience.title == "project twin"
        assert hits[1].experience.title == "org twin"

    def test_hit_dict_carries_scope_and_source(self, tmp_path, monkeypatch):
        store = self._loaded(tmp_path, monkeypatch)
        hits = recall(store, RecallQuery(task="deploy", components=["api"],
                                         environment="prod"))
        d = hits[1].to_dict()
        assert d["scope"] == "org-shared"


class TestProjectTeamField:
    def test_team_parsed_and_validated(self, tmp_path, monkeypatch):
        import yaml as _yaml
        from compoundops.manifest.loader import load_manifest
        ops = tmp_path / ".ops"
        ops.mkdir()
        (ops / "project-ops.yaml").write_text(
            "project: {name: p, team: reid}\n"
            "environments: {dev: {type: local}}\nservices: {}\n")
        m = load_manifest(tmp_path)
        assert m.project.team == "reid"
        from compoundops.experience.store import org_team_of
        assert org_team_of(tmp_path) == "reid"


class TestPromote:
    def _setup(self, tmp_path, monkeypatch, *, team="reid",
               status="verified"):
        org = tmp_path / "org"
        monkeypatch.setenv("COMPOUNDOPS_ORG_EXPERIENCES", str(org))
        proj = _project(tmp_path, team=team)
        store_dir = proj / ".ops" / "knowledge" / "experiences"
        store_dir.mkdir(parents=True, exist_ok=True)
        (store_dir / "EXP-0007.md").write_text(
            EXP_TEMPLATE.format(n="0007", title="gpu oom after index build",
                                task="deploy", components="vector",
                                envs="prod", severity="high", extra="")
            .replace("status: verified", f"status: {status}"))
        return proj, org

    def test_promote_defaults_to_team_scope_with_provenance(
            self, tmp_path, monkeypatch):
        proj, org = self._setup(tmp_path, monkeypatch)
        import yaml as _yaml
        from compoundops.experience.store import ExperienceStore
        store = ExperienceStore.load(proj)
        promoted = store.promote("EXP-0007", org, project_name="proj-a")
        assert (org / "teams" / "reid" / f"{promoted.id}.md").exists()
        fm = _yaml.safe_load(
            (org / "teams" / "reid" / f"{promoted.id}.md").read_text()
            .split("---")[1])
        assert fm["source_project"] == "proj-a"
        assert fm["source_id"] == "EXP-0007"
        assert fm["promoted_at"]
        assert fm["status"] == "verified"
        assert promoted.id != "EXP-0007" and promoted.id.startswith("EXP-")

    def test_promote_shared_scope(self, tmp_path, monkeypatch):
        proj, org = self._setup(tmp_path, monkeypatch)
        from compoundops.experience.store import ExperienceStore
        store = ExperienceStore.load(proj)
        promoted = store.promote("EXP-0007", org, project_name="proj-a",
                                 scope="shared")
        assert (org / "shared" / f"{promoted.id}.md").exists()

    def test_candidate_refused(self, tmp_path, monkeypatch):
        proj, org = self._setup(tmp_path, monkeypatch, status="candidate")
        from compoundops.experience.store import ExperienceStore, ExperienceError
        store = ExperienceStore.load(proj)
        with pytest.raises(ExperienceError, match="verified"):
            store.promote("EXP-0007", org, project_name="proj-a")

    def test_duplicate_source_refused_then_forced(self, tmp_path, monkeypatch):
        proj, org = self._setup(tmp_path, monkeypatch)
        from compoundops.experience.store import ExperienceStore, ExperienceError
        store = ExperienceStore.load(proj)
        store.promote("EXP-0007", org, project_name="proj-a",
                      scope="shared")
        with pytest.raises(ExperienceError, match="already promoted"):
            store.promote("EXP-0007", org, project_name="proj-a",
                          scope="shared")
        store.promote("EXP-0007", org, project_name="proj-a",
                      scope="shared", force=True)  # re-promote overwrites

    def test_team_scope_requires_declared_team(self, tmp_path, monkeypatch):
        proj, org = self._setup(tmp_path, monkeypatch, team=None)
        from compoundops.experience.store import ExperienceStore, ExperienceError
        store = ExperienceStore.load(proj)
        with pytest.raises(ExperienceError, match="team"):
            store.promote("EXP-0007", org, project_name="proj-a",
                          scope="team")


class TestPromoteCLI:
    def test_cli_promote_flow(self, tmp_path, monkeypatch, capsys):
        import compoundops.cli.main as cli
        monkeypatch.setenv("COMPOUNDOPS_ORG_EXPERIENCES", str(tmp_path / "org"))
        proj = _project(tmp_path, team="reid")
        store_dir = proj / ".ops" / "knowledge" / "experiences"
        store_dir.mkdir(parents=True, exist_ok=True)
        (store_dir / "EXP-0003.md").write_text(
            EXP_TEMPLATE.format(n="0003", title="lesson",
                                task="deploy", components="api",
                                envs="prod", severity="high", extra=""))
        code = cli.main(["experience", "promote", "EXP-0003",
                         "--project-dir", str(proj)])
        assert code == 0
        out = capsys.readouterr().out
        assert "promoted EXP-0003" in out and "org-team" in out
        assert list((tmp_path / "org" / "teams" / "reid").glob("EXP-*.md"))

    def test_cli_promote_without_env_var_exits_3(self, tmp_path, monkeypatch):
        import compoundops.cli.main as cli
        monkeypatch.delenv("COMPOUNDOPS_ORG_EXPERIENCES", raising=False)
        proj = _project(tmp_path)
        code = cli.main(["experience", "promote", "EXP-0003",
                         "--project-dir", str(proj)])
        assert code == 3
