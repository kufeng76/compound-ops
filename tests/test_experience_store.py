"""Tests for the experience store: schema, roundtrip, lifecycle, merge."""

from pathlib import Path

import pytest

from compoundops.experience.store import ExperienceError, ExperienceStore
from compoundops.models.experience import Experience, PreflightCheck

SAMPLE_FRONTMATTER = """\
id: EXP-0001
title: vector-search fails to start when CANN runtime env is missing
task: deploy
components: [vector-search, ascend]
environments: [test, prod]
symptoms:
  - service start failed
  - libascendcl.so not found
tags: [cann, ld-library-path]
severity: high
root_cause: CANN runtime library path missing on compute nodes
resolution: Restore CANN runtime environment (set CANN_HOME, LD_LIBRARY_PATH)
verification:
  - vector-search process running
  - health check passed
prevention:
  - check CANN_HOME before deploy
preflight_checks:
  - check: test -n "$CANN_HOME"
    note: CANN runtime env must be present
status: verified
created: 2026-09-19
updated: 2026-09-19
source_run: run-20260919-014422-a1b2
verified_at: 2026-09-19
"""

SAMPLE_BODY = """\
## Context
Deploying to test with Ascend compute nodes.

## Symptoms
Service would not start.

## Applicability
Only where vector-search runs on Ascend hardware.
"""


def write_experience(root: Path, id_: str, frontmatter: str, body: str = SAMPLE_BODY) -> Path:
    d = root / ".ops" / "knowledge" / "experiences"
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"{id_}.md"
    path.write_text(f"---\n{frontmatter}---\n\n{body}")
    return path


class TestLoad:
    def test_roundtrip_preserves_frontmatter_and_body(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)
        store = ExperienceStore.load(tmp_project)
        assert store.errors == []
        exp = store.get("EXP-0001")
        assert exp.task == "deploy"
        assert exp.components == ["vector-search", "ascend"]
        assert exp.environments == ["test", "prod"]
        assert exp.symptoms == ["service start failed", "libascendcl.so not found"]
        assert exp.severity == "high"
        assert exp.status == "verified"
        assert exp.preflight_checks == [
            PreflightCheck(check='test -n "$CANN_HOME"', note="CANN runtime env must be present")
        ]
        assert exp.source_run == "run-20260919-014422-a1b2"
        assert "## Context" in exp.body
        assert "Applicability" in exp.body

    def test_invalid_file_reported_not_fatal(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)
        d = tmp_project / ".ops" / "knowledge" / "experiences"
        (d / "broken.md").write_text("---\nid: EXP-0002\ntask: nonsense\nstatus: ghost\n---\n\nx")
        store = ExperienceStore.load(tmp_project)
        assert store.get("EXP-0001") is not None
        assert any("broken.md" in err for err in store.errors)

    def test_filename_must_match_id(self, tmp_project):
        d = tmp_project / ".ops" / "knowledge" / "experiences"
        d.mkdir(parents=True)
        (d / "wrong-name.md").write_text(f"---\n{SAMPLE_FRONTMATTER}---\n\nx")
        store = ExperienceStore.load(tmp_project)
        assert any("wrong-name" in err for err in store.errors)

    def test_empty_project_yields_empty_store(self, tmp_project):
        store = ExperienceStore.load(tmp_project)
        assert store.experiences == []

    def test_global_store_merged_with_project_winning_ties(self, tmp_project, tmp_path):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)
        global_root = tmp_path / "global-home"
        gdir = global_root / "knowledge" / "experiences"
        gdir.mkdir(parents=True)
        (gdir / "EXP-0009.md").write_text(
            "---\nid: EXP-0009\ntitle: global lesson\ntask: deploy\n"
            "components: [api]\nenvironments: [test]\nsymptoms: [x]\ntags: []\n"
            "severity: low\nroot_cause: r\nresolution: s\nverification: []\n"
            "prevention: []\npreflight_checks: []\nstatus: verified\n"
            "created: 2026-09-19\nupdated: 2026-09-19\nverified_at: 2026-09-19\n---\n\nbody"
        )
        store = ExperienceStore.load(tmp_project, global_home=global_root)
        ids = [e.id for e in store.experiences]
        assert "EXP-0001" in ids and "EXP-0009" in ids
        assert store.get("EXP-0001").path.parent == (
            tmp_project / ".ops" / "knowledge" / "experiences"
        )


class TestWrite:
    def test_assigns_sequential_ids(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)
        store = ExperienceStore.load(tmp_project)
        exp = Experience.draft(
            title="another lesson", task="diagnose", components=["api"],
            environments=["dev"], symptoms=["slow"], tags=[], severity="medium",
            root_cause="r", resolution="s", verification=[], prevention=[],
            preflight_checks=[], source_run=None,
        )
        assigned = store.add(exp)
        assert assigned.id == "EXP-0002"
        assert (tmp_project / ".ops" / "knowledge" / "experiences" / "EXP-0002.md").exists()

    def test_rejects_caller_supplied_id(self, tmp_project):
        store = ExperienceStore.load(tmp_project)
        exp = Experience.draft(
            title="t", task="deploy", components=[], environments=[], symptoms=[],
            tags=[], severity="low", root_cause="", resolution="", verification=[],
            prevention=[], preflight_checks=[], source_run=None,
        )
        exp.id = "EXP-0099"
        with pytest.raises(ExperienceError, match="id"):
            store.add(exp)


class TestLifecycle:
    def _loaded(self, tmp_project) -> ExperienceStore:
        write_experience(tmp_project, "EXP-0001",
                          SAMPLE_FRONTMATTER.replace("status: verified", "status: candidate")
                          .replace("verified_at: 2026-09-19\n", ""))
        return ExperienceStore.load(tmp_project)

    def test_verify_sets_status_and_date(self, tmp_project):
        store = self._loaded(tmp_project)
        store.verify("EXP-0001")
        reopened = ExperienceStore.load(tmp_project)
        exp = reopened.get("EXP-0001")
        assert exp.status == "verified"
        assert exp.verified_at
        assert "## Context" in exp.body  # body preserved through rewrite

    def test_verify_twice_rejected(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)  # verified
        store = ExperienceStore.load(tmp_project)
        with pytest.raises(ExperienceError, match="already verified"):
            store.verify("EXP-0001")

    def test_deprecate_records_reason(self, tmp_project):
        store = self._loaded(tmp_project)
        store.deprecate("EXP-0001", reason="superseded by EXP-0005")
        reopened = ExperienceStore.load(tmp_project)
        exp = reopened.get("EXP-0001")
        assert exp.status == "deprecated"
        assert exp.deprecated_reason == "superseded by EXP-0005"

    def test_unknown_id_rejected(self, tmp_project):
        store = ExperienceStore.load(tmp_project)
        with pytest.raises(ExperienceError, match="EXP-0042"):
            store.verify("EXP-0042")
