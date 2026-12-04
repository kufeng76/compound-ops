"""Tests for learn: candidate extraction from run records."""

from pathlib import Path

import pytest

from compoundops.experience.learn import LearnError, learn_from_run
from compoundops.experience.store import ExperienceStore
from compoundops.run.recorder import RunRecorder
from compoundops.models.run import RunStatus

from test_experience_store import write_experience, SAMPLE_FRONTMATTER


def record_run(tmp_project: Path, *, status: RunStatus, problems: list[str],
               resolution: str = "", task: str = "deploy",
               output_evidence: str | None = "Error: simulated failure line",
               ) -> RunRecorder:
    rec = RunRecorder.create(root=tmp_project, project="demo-app",
                             environment="test", task=task, mode="apply")
    if output_evidence is not None:
        rec.add_evidence(f"{task}-output.txt", output_evidence)
    rec.finish(status, problems=problems, resolution=resolution,
               recalled=["EXP-0000"])
    return rec


class TestLearn:
    def test_candidate_from_failed_run(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["vector-search start failed: libascendcl.so not found"],
                         resolution="restored CANN runtime env")
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir)
        assert exp.id == "EXP-0001"
        assert exp.status == "candidate"
        assert exp.task == "deploy"
        assert exp.environments == ["test"]
        assert any("libascendcl.so" in s for s in exp.symptoms)
        assert exp.source_run == rec.run_id
        path = tmp_project / ".ops" / "knowledge" / "experiences" / "EXP-0001.md"
        assert path.exists()
        content = path.read_text()
        assert "## Root Cause" in content and "## Prevention" in content
        assert rec.run_id in content  # evidence pointer preserved

    def test_components_default_to_manifest_services(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.failed, problems=["x failed"])
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir)
        assert set(exp.components) == {"api", "vector-search", "frontend"}

    def test_noise_gate_refuses_clean_successful_run(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.successful, problems=[],
                         resolution="nothing to report")
        store = ExperienceStore.load(tmp_project)
        with pytest.raises(LearnError, match="nothing durable"):
            learn_from_run(store, rec.run_dir)

    def test_noise_gate_overridable_with_force(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.successful, problems=[])
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir, force=True)
        assert exp.status == "candidate"

    def test_duplicate_lesson_refused_with_existing_id(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)  # deploy/vector-search
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["vector-search service start failed"])
        store = ExperienceStore.load(tmp_project)
        with pytest.raises(LearnError, match="EXP-0001"):
            learn_from_run(store, rec.run_dir)

    def test_duplicate_overridable_with_force(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["vector-search service start failed"])
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir, force=True)
        assert exp.id == "EXP-0002"

    def test_unrelated_lesson_not_flagged_duplicate(self, tmp_project):
        write_experience(tmp_project, "EXP-0001", SAMPLE_FRONTMATTER)  # deploy/vector-search
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["mysql connection refused"], task="verify")
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir)
        assert exp.id == "EXP-0002"

    def test_missing_run_directory(self, tmp_project):
        store = ExperienceStore.load(tmp_project)
        with pytest.raises(LearnError, match="run"):
            learn_from_run(store, tmp_project / ".ops" / "runs" / "run-nope-0000")

    def test_failed_run_without_output_evidence_refused(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["deploy command failed (exit=1)"],
                         output_evidence=None)
        store = ExperienceStore.load(tmp_project)
        with pytest.raises(LearnError, match="no captured command output"):
            learn_from_run(store, rec.run_dir)

    def test_no_output_evidence_overridable_with_force(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["deploy command failed (exit=1)"],
                         output_evidence=None)
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir, force=True)
        assert exp.status == "candidate"

    def test_symptoms_extracted_from_output_evidence(self, tmp_project):
        rec = record_run(tmp_project, status=RunStatus.failed,
                         problems=["deploy command failed (exit=1)"],
                         output_evidence=(
                             "pulling image...\n"
                             "Error: [Errno 13] Permission denied: '/app/config.container.json'\n"
                             "exit status 1\n"))
        store = ExperienceStore.load(tmp_project)
        exp = learn_from_run(store, rec.run_dir)
        assert any("Permission denied" in s for s in exp.symptoms)
        assert "deploy command failed (exit=1)" in exp.symptoms
        assert "Permission denied" in exp.title
