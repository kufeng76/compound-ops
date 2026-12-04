"""Rule-based experience recall (docs/experience-loop.md section 4).

No embeddings, no index: frontmatter + body text, fixed weights:
    task match          +3
    component match     +3
    environment match   +2
    symptom/tag match   +2
    keyword match       +1 each, capped at +3 total
Default pool: verified experiences only. Top-K, zero-score never returned.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from compoundops.experience.store import ExperienceStore
from compoundops.models.experience import Experience


@dataclass
class RecallQuery:
    task: str | None = None
    components: list[str] | None = None
    environment: str | None = None
    symptoms: list[str] | None = None
    keywords: str | None = None  # free text; tokens scored against full text

    def to_dict(self) -> dict:
        return {
            "task": self.task,
            "components": self.components or [],
            "environment": self.environment,
            "symptoms": self.symptoms or [],
            "keywords": self.keywords or "",
        }


@dataclass
class RecallHit:
    experience: Experience
    score: int
    matched: dict[str, list[str]]
    trust: str  # "verified" | "candidate"

    def to_dict(self) -> dict:
        return {
            "id": self.experience.id,
            "title": self.experience.title,
            "task": self.experience.task,
            "status": self.experience.status,
            "severity": self.experience.severity,
            "score": self.score,
            "matched": self.matched,
            "trust": self.trust,
            "prevention": self.experience.prevention,
            "preflight_checks": [c.to_dict() for c in self.experience.preflight_checks],
            "source_run": self.experience.source_run,
            "scope": self.experience.scope or "project",
            "source_project": self.experience.source_project,
            "path": str(self.experience.path) if self.experience.path else None,
        }


def recall(
    store: ExperienceStore,
    query: RecallQuery,
    *,
    top: int = 5,
    include_candidates: bool = False,
) -> list[RecallHit]:
    hits: list[RecallHit] = []
    for exp in store.experiences:
        if exp.status == "deprecated":
            continue
        if exp.status == "candidate" and not include_candidates:
            continue
        score, matched = _score(exp, query)
        if score <= 0:
            continue
        hits.append(RecallHit(
            experience=exp, score=score, matched=matched,
            trust=exp.status if exp.status in ("verified", "candidate") else "verified",
        ))
    # project experiences win score ties over personal/org ones
    scope_order = {"": 0, "project": 0, "personal": 1,
                   "org-shared": 2, "org-team": 2}
    hits.sort(key=lambda h: (-h.score, scope_order.get(h.experience.scope, 2),
                             h.experience.id))
    return hits[:top]


def _score(exp: Experience, q: RecallQuery) -> tuple[int, dict[str, list[str]]]:
    score = 0
    matched: dict[str, list[str]] = {}

    if q.task and exp.task == q.task:
        score += 3
        matched["task"] = [exp.task]

    comp_matches = _overlap(q.components or [], exp.components)
    if comp_matches:
        score += 3
        matched["component"] = comp_matches

    if q.environment and q.environment in exp.environments:
        score += 2
        matched["environment"] = [q.environment]

    symptom_matches = _term_matches(
        (q.symptoms or []) + _tokens(q.keywords), exp.symptoms + exp.tags
    )
    if symptom_matches:
        score += 2
        matched["symptom"] = symptom_matches

    # keyword bucket: query tokens found anywhere in the experience text
    full_text = " ".join([
        exp.title, exp.task, " ".join(exp.components), " ".join(exp.environments),
        " ".join(exp.symptoms), " ".join(exp.tags), exp.root_cause, exp.resolution,
        " ".join(exp.prevention), exp.body,
    ]).lower()
    keyword_hits: list[str] = []
    for token in _tokens(q.keywords):
        if token in full_text:
            keyword_hits.append(token)
            if len(keyword_hits) >= 3:
                break
    if keyword_hits:
        score += len(keyword_hits)  # +1 each, capped at 3 by the loop bound
        matched["keyword"] = keyword_hits

    return score, matched


def _overlap(query_items: list[str], exp_items: list[str]) -> list[str]:
    """Case-insensitive substring overlap, both directions."""
    found: list[str] = []
    for q in query_items:
        ql = q.lower()
        for e in exp_items:
            el = e.lower()
            if ql in el or el in ql:
                found.append(e)
                break
    return found


def _term_matches(query_terms: list[str], exp_terms: list[str]) -> list[str]:
    """Any exp term/token appearing inside a query term or vice versa."""
    found: list[str] = []
    for q in query_terms:
        ql = q.lower()
        for e in exp_terms:
            el = e.lower()
            if ql in el or el in ql:
                if e not in found:
                    found.append(e)
    return found


def _tokens(text: str | None) -> list[str]:
    if not text:
        return []
    return [t for t in text.lower().replace(",", " ").split() if len(t) > 2]
