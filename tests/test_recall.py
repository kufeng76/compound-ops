"""Tests for rule-based experience recall and ranking (docs/experience-loop.md
section 4: task +3, component +3, environment +2, symptom/tag +2, keyword +1
each capped at +3; verified-only by default; Top-K)."""

import pytest

from compoundops.experience.recall import RecallQuery, recall
from compoundops.experience.store import ExperienceStore
from compoundops.models.experience import Experience, PreflightCheck

from test_experience_store import write_experience


def make_exp(**overrides) -> Experience:
    exp_id = overrides.pop("id", "")
    status = overrides.pop("status", "verified")
    fields = dict(
        title="lesson", task="deploy", components=["api"], environments=["dev"],
        symptoms=["slow"], tags=[], severity="medium", root_cause="r",
        resolution="s", verification=[], prevention=[], preflight_checks=[],
    )
    fields.update(overrides)
    return Experience(
        id=exp_id, status=status, created="2026-09-19", updated="2026-09-19",
        body="context " + " ".join(str(v) for v in fields.values()), **fields,
    )


@pytest.fixture
def store(tmp_project) -> ExperienceStore:
    store = ExperienceStore(project_root=tmp_project)
    store.experiences = [
        make_exp(id="EXP-0001"),                                        # task match only
        make_exp(id="EXP-0002", task="deploy", components=["vector-search"]),  # + component
        make_exp(id="EXP-0003", task="diagnose", components=["vector-search"],
                 environments=["test"], symptoms=["service start failed"]),  # comp+env+symptom
        make_exp(id="EXP-0004", status="deprecated", components=["api"]),
        make_exp(id="EXP-0005", status="candidate", components=["api"]),
        make_exp(id="EXP-0006", task="deploy", tags=["cann", "ld-library-path"]),
    ]
    return store


class TestScoring:
    def test_task_match_scores_three(self, store):
        hits = recall(store, RecallQuery(task="deploy"))
        top = {h.experience.id: h for h in hits}
        assert top["EXP-0001"].score == 3

    def test_component_overlap_substring_case_insensitive(self, store):
        hits = recall(store, RecallQuery(task="deploy", components=["Vector-Search"]))
        top = {h.experience.id: h for h in hits}
        assert top["EXP-0002"].score == 3 + 3

    def test_environment_and_symptom_signals(self, store):
        hits = recall(store, RecallQuery(
            environment="test",
            symptoms=["service start failed on vector-search"],
        ))
        top = {h.experience.id: h for h in hits}
        # component (no components in query) + environment +2 + symptom +2
        assert top["EXP-0003"].score == 2 + 2
        assert "environment" in top["EXP-0003"].matched
        assert "symptom" in top["EXP-0003"].matched

    def test_keyword_bucket_capped_at_three(self, store):
        # tokens present in the experience's text but not in symptoms/tags,
        # more than three supplied -> bucket caps at +3
        hits = recall(store, RecallQuery(task="deploy",
                                         keywords="lesson medium deploy context also"))
        top = {h.experience.id: h for h in hits}
        assert top["EXP-0001"].score == 3 + 3  # task + capped keywords
        assert len(top["EXP-0001"].matched["keyword"]) == 3

    def test_zero_score_not_returned(self, store):
        hits = recall(store, RecallQuery(task="health"))
        ids = [h.experience.id for h in hits]
        assert ids == []

    def test_tags_match_symptom_terms(self, store):
        hits = recall(store, RecallQuery(symptoms=["ld-library-path broken"]))
        assert [h.experience.id for h in hits] == ["EXP-0006"]


class TestRanking:
    def test_ranks_highest_first(self, store):
        hits = recall(store, RecallQuery(task="deploy", components=["vector-search"]))
        scores = [h.score for h in hits]
        assert scores == sorted(scores, reverse=True)
        assert hits[0].experience.id == "EXP-0002"

    def test_top_k_limit(self, store):
        hits = recall(store, RecallQuery(task="deploy"), top=1)
        assert len(hits) == 1

    def test_matched_breakdown_explains_score(self, store):
        hits = recall(store, RecallQuery(task="deploy", components=["api"]))
        top = {h.experience.id: h for h in hits}
        matched = top["EXP-0001"].matched
        assert matched.get("task") and matched.get("component")


class TestPool:
    def test_deprecated_never_recalled(self, store):
        hits = recall(store, RecallQuery(task="deploy", components=["api"]))
        ids = [h.experience.id for h in hits]
        assert "EXP-0004" not in ids

    def test_candidates_excluded_by_default(self, store):
        hits = recall(store, RecallQuery(components=["api"]))
        ids = [h.experience.id for h in hits]
        assert "EXP-0005" not in ids

    def test_candidates_included_with_flag_and_labeled(self, store):
        hits = recall(store, RecallQuery(components=["api"]), include_candidates=True)
        by_id = {h.experience.id: h for h in hits}
        assert by_id["EXP-0005"].trust == "candidate"
        assert by_id["EXP-0001"].trust == "verified"

    def test_hit_serializes_with_preflight(self, store, tmp_project):
        store.experiences.append(make_exp(
            id="EXP-0007", components=["api"],
            path=tmp_project / ".ops" / "knowledge" / "experiences" / "EXP-0007.md",
            preflight_checks=[PreflightCheck(check="true")],
        ))
        hits = recall(store, RecallQuery(task="deploy", components=["api"]))
        payload = [h.to_dict() for h in hits]
        top = next(p for p in payload if p["id"] == "EXP-0007")
        assert top["preflight_checks"][0]["check"] == "true"
        assert top["path"]
