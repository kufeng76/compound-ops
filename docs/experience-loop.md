# The Experience Loop

This document specifies CompoundOps' most important capability: operational memory.
The design goal is that **every real task executed through CompoundOps makes the
next similar task safer or faster.**

The loop CompoundOps closes is not `Task → Execute`. It is:

```
Task
 → Recall Experience        (what do we already know about this?)
 → Inspect                  (what is actually true right now?)
 → Preflight                (can known risks be checked in advance?)
 → Plan                     (decide, with known risks on the table)
 → Execute                  (deterministic executor, full logging)
 → Verify                   (evidence that it worked)
 → Record                   (run record: commands, outputs, evidence)
 → Learn                    (lesson candidate extracted from the run)
 → Human Review             (governance gate — the agent cannot self-verify)
 → Verified Experience      (enters the trusted recall pool)
 → ... next similar task's Recall
```

## 1. Storage

Experiences are Markdown files with YAML frontmatter. No database, no vector
store, no indexing service. Git is the transport, review, and audit mechanism.

Two stores are searched, merged at recall time (project store wins ties — it is
more specific):

| Store | Path | Purpose |
|---|---|---|
| Project | `<project>/.ops/knowledge/experiences/*.md` | Lessons about this project; committed to the project repo |
| Global | `$COMPOUNDOPS_HOME/knowledge/experiences/*.md` (default `~/.compoundops`) | Cross-project org knowledge |

## 2. Experience schema

One file per experience. Filename must match the frontmatter `id`
(e.g. `EXP-0007.md`). The store assigns sequential IDs; humans and agents never
invent them.

```yaml
---
id: EXP-0007                      # required, unique, assigned by the store
title: vector-search fails to start when CANN runtime env is missing
task: deploy                      # deploy | test | verify | health | diagnose | inspect | rollback | generic
components:                       # free-form; matched against manifest service names and recall queries
  - vector-search
  - ascend
environments: [test, prod]        # where this lesson applies
symptoms:                         # what the operator/agent observed; matched during diagnose recall
  - service start failed
  - libascendcl.so not found
tags: [cann, ld-library-path]     # additional match keywords
severity: high                    # high | medium | low
root_cause: CANN runtime library path missing on compute nodes
resolution: Restore CANN runtime environment (set CANN_HOME, LD_LIBRARY_PATH)
verification:                     # how we proved the fix worked
  - vector-search process running
  - health check passed
prevention:                       # human-readable prevention notes (goes into plans)
  - check CANN_HOME before deploy
  - check LD_LIBRARY_PATH includes CANN lib path
preflight_checks:                 # OPTIONAL machine-runnable checks: shell command that must exit 0
  - check: test -n "$CANN_HOME"
    note: CANN runtime env must be present on compute nodes
status: candidate                 # candidate | verified | deprecated  (see lifecycle)
created: 2026-09-19
updated: 2026-09-19
source_run: run-20260919-014422-a1b2   # provenance: which run produced this lesson
verified_at:                      # set when a human verifies
---
## Context
(what system, what environment, what we were doing)

## Symptoms
(observable evidence, verbatim where possible)

## Evidence
(file paths under .ops/runs/<run-id>/evidence/, commands + outputs)

## Investigation
(hypotheses considered, how each was confirmed or eliminated)

## Root Cause
(the confirmed cause, and why we believe it)

## Resolution
(exactly what was changed)

## Verification
(what was checked after the change, with results)

## Prevention
(how to detect or avoid this next time; mirror of the frontmatter, plus rationale)

## Applicability
(when this lesson does NOT apply — guards against over-fitting)
```

Validation rules (enforced on load and on write):

- `id` matches `EXP-\d{4}` and is unique within its store.
- `status` ∈ {candidate, verified, deprecated}.
- `task` ∈ the workflow vocabulary above.
- `severity` ∈ {high, medium, low}.
- `symptoms`, `prevention`, `verification` are lists of strings.
- `preflight_checks` entries have a `check` command; `note` optional.
- Only the store may assign `id`; `learn` rejects caller-supplied ids.
- `verified` status requires `verified_at`; only settable via the human-run
  `experience verify` command (see lifecycle).

## 3. Lifecycle & governance

The agent is **not** allowed to write its own judgments into the trusted pool.

```
Problem → Diagnose → Fix → Verify → Lesson Candidate → HUMAN Review → Verified Experience
                                                                      (deprecated when stale)
```

| Transition | Command | Who may run it |
|---|---|---|
| → candidate | `compoundops learn [--run <run-id>]` | Agent (drafts from run record) or human |
| candidate → verified | `compoundops experience verify <id>` | **Human only** (the skill forbids the agent from self-verifying) |
| any → deprecated | `compoundops experience deprecate <id> [--reason ...]` | Human (or agent with explicit human instruction, recorded in the command log) |

`learn` never invents content wholesale: it extracts structured facts from a run
record (task, environment, components touched, commands run, problems found,
resolution, verification results) and writes a candidate whose narrative
sections are scaffolded for a human/agent to fill in. The candidate's
`source_run` keeps provenance auditable.

## 4. Recall

Any important task — especially `deploy`, `verify` after changes, `diagnose`,
`rollback` — begins with `compoundops recall`. Recall uses rule-based scoring over
frontmatter + body text. No embeddings.

Query inputs (all optional, taken from the workflow context or CLI flags):

- `task` — the workflow being started
- `components` — manifest services in scope
- `environment` — target env name
- `symptoms` / `keywords` — free text (for diagnose: the observed symptom)

Scoring (first match per category gates the category weight; keyword bucket is
bounded):

| Signal | Points |
|---|---|
| `exp.task == query.task` | +3 |
| any component overlap (case-insensitive substring on both sides) | +3 |
| `query.environment ∈ exp.environments` | +2 |
| any symptom/tag term matches query symptom/keyword terms | +2 |
| each query keyword found in full experience text | +1 each, capped at +3 total |

Default pool: **verified experiences only** (`--include-candidates` adds
candidates — diagnose does this, since the freshest lesson is often still
unreviewed; candidates are labeled `trust: candidate` in output).

In v0.23.0, deploy selects up to five verified matches independently
of the display ranking. It runs checks from that verified snapshot through the
READ guard, even on APPLY. A later edit takes effect on the next recall.

Deploy's recall surfaces candidates as display-only entries (no preflight
execution, no blocking); `diagnose` and `recall --include-candidates` expand
them. `learn` refuses failed runs with no captured output evidence
(`--force` overrides).

Output: Top-K (default K=5, `--top`), each with `score`, `matched`
(the signals that fired), and `preflight_checks` if present. `--json` for
agents; human mode prints a ranked list. Experiences scoring 0 are not returned.

## 5. Experience → preflight injection (the Demo C mechanism)

Recall is not advisory decoration. In the `deploy` workflow:

```
Recall → for each recalled experience with preflight_checks:
            run each check command on the target environment (READ mode)
          collect results → known-risk list
      → risks appear in the plan (and in --mode plan output)
      → if any check from a severity:high experience FAILS:
           apply mode refuses to proceed without --accept-risks
```

This is how "one incident makes the next similar operation safer" becomes
mechanical rather than aspirational: a past incident contributes a check, the
check runs before the change, and a failing check blocks (or at least surfaces)
the risk before anything is deployed.

Experiences without `preflight_checks` still contribute: their `prevention`
notes are printed in the plan's "Known risks from experience" section for the
agent and human to read.

## 6. Org-level sharing (v0.11.0)

A second scope layer above the project store, file-based — the org library
is a plain git repo; its git access is both the sync and the permission
mechanism. No service, no index.

- **Layout**: `$COMPOUNDOPS_ORG_EXPERIENCES` -> `<root>/shared/*.md`
  (everyone) + `<root>/teams/<team>/*.md` (projects declaring
  `project.team: <team>`). Feature off unless the env var is set.
- **Loading**: `ExperienceStore.load` merges project -> personal
  (~/.compoundops) -> org shared + own team, in that priority; entries
  carry `scope` and (when promoted) `source_project`/`source_id`/
  `promoted_at`. ID collisions: project wins, loser recorded in
  store.errors. Zero call-site changes — deploy preflight, diagnose,
  run-task recall and the CLI all blend org experiences automatically.
- **Recall**: same rule scoring; ties go to project entries (scope order);
  hits expose scope + source_project. Verified org experiences participate
  in deploy preflight injection exactly like local verified ones — the
  "pit A hit, B's deploy blocks" mechanism. Candidates stay display-only,
  org included.
- **Promotion**: `compoundops experience promote <EXP-ID> [--scope
  shared|team] [--force]` copies a VERIFIED project experience (the
  project's human verify gate is the review handoff) with a fresh org id
  and provenance; duplicates refused unless forced; commit+push the org
  repo to publish. Org-side edits/deprecation happen in that repo's git
  flow.
- **Sensitivity**: directory structure is the filter (teams/ reaches only
  projects declaring the team); actual read access is the org repo's clone
  permissions. promote is a deliberate human act on verified, captured-
  redacted content — anything internal goes to teams/ or stays
  un-promoted.

## 7. What CompoundOps deliberately does not build

No vector database, no GraphRAG, no knowledge graph, no embedding pipeline, no
automatic conflict resolution between experiences, no experience ranking
quality metrics beyond the rule score. If the loop proves valuable, those are
questions for a future release.
