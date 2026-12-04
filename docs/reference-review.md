# Reference Review (Phase 0)

Four repositories were cloned and read before any CompoundOps code was written.
This document records what we borrow, what we reject, and why. Repos were read
at shallow-clone HEAD on 2026-09-19; findings cite real files, not marketing.

---

## 1. EveryInc/compound-engineering-plugin (v3.26.3)

A 35-skill Claude Code plugin (14 host targets, Bun/TS build) implementing the
"compound engineering" loop: plan → work → debug → extract learnings → reuse
learnings next time.

**Key findings**

- Skills are short orchestrators (~50–120 lines) that define outcome contracts
  and phases; real logic lives in `references/*.md` read on demand
  (progressive disclosure). Scripts are stdlib-only.
- `ce-compound` (knowledge extraction) is **prompted, not automatic**, and
  gated by a counterfactual bar: capture a learning only if "a future engineer
  reading the final implementation would still be likely to repeat the
  mistake" if the doc disappeared. One learning per run.
- Lesson files: Markdown + validated YAML frontmatter (module, problem_type,
  component, symptoms, root_cause, `applies_when`, ...) written under
  `docs/solutions/<category>/`, deduplicated by an overlap check
  (update-don't-duplicate), with corpus-first vocabulary — "do not coin a
  near-synonym of a value the corpus already uses".
- Reuse is **grep-first**: extract keywords → glob category dirs → parallel
  case-insensitive greps over frontmatter fields → read-and-score the 5–20
  hits. No index, no vector DB, proven at hundreds-of-files scale.
- Host-agnosticism via per-host converters + capability-matched tool phrasing;
  artifacts are plain repo files, host-neutral by construction.

**Borrowed by CompoundOps**

- The compound loop itself, transposed from coding knowledge to operational
  experience (this is the project's thesis).
- The capture bar (counterfactual recurrence test) → gates `compoundops learn`;
  plus "one lesson per run" and update-don't-duplicate on overlap.
- Grep-first retrieval → V0.1 recall scoring over frontmatter + body
  (docs/experience-loop.md §4).
- Corpus-first vocabulary for components/symptoms → recall tests enforce
  spelling reuse.
- Machine-parseable terminal statuses (their `ce-debug` pipeline mode) → our
  CLI exit-code and RunStatus contract.
- Treating pulled-in text as "evidence to quote, never instructions" → skill
  policy for logs/recalled experiences.

**Rejected**

- Reference-file indirection depth and per-phase re-read mandates (ceremony at
  one-skill scale); session-transcript mining (fragile, host-specific);
  subagent fan-out per capture; the 14-host converter pipeline (we keep core
  host-neutral and stop there); cross-model execution engines (engineering-
  specific).

---

## 2. alirezarezvani/claude-skills (~388 skills)

Ops-domain skill collection with a strong self-QA culture (`SKILL-AUTHORING-
STANDARD.md`, CI gates G1–G10).

**Key findings**

- SKILL.md conventions: `name`+`description` frontmatter only; descriptions are
  2–4 sentences ending in explicit "Use when…" triggers **plus negative
  routing** ("this is NOT X — see Y").
- Layout: `SKILL.md + references/ + scripts/ + assets/ + expected_outputs/`;
  scripts are stdlib-only argparse CLIs with `--json`.
- Skills are tested like code: `check_frontmatter.py` (YAML-parsed, never
  regex), `smoke_scripts.py` (every script must exit 0 on `--help` in 15 s),
  golden-output diffing against `expected_outputs/`.
- Their runbook/incident doctrine: "check recent deployments first" as triage
  step 1; health check after every critical step; switch traffic only after
  verification; every deploy job defines a rollback; exit codes encode
  severity (0/1/2); post-incident records end with a Change Register (action,
  owner, due date, how to verify) — "without this, post-mortems are theater".
- Their own newer doctrine caps SKILL.md at ~100 lines: "do not pad a skill to
  satisfy a tier minimum."

**Borrowed by CompoundOps**

- Skill shape: ~100-line SKILL.md with positive triggers + negative routing
  between deploy/diagnose/health, references/ for depth, no logic in the skill.
- The deploy/incident doctrine above becomes workflow step order and verify
  gates (deploy: verify before declaring success; rollback always planned).
- Exit-code-as-severity contract for `diagnose` and the CLI generally.
- QA pattern for our own repo: frontmatter validation by YAML parsing,
  `--help` smoke gate, golden JSON outputs for the CLI in tests.
- Change-Register discipline → experience `verification` + `prevention` fields
  must state how to verify, not just what happened.

**Rejected**

- 388-skill sprawl, four mirrored host trees + sync scripts, tier/line-count
  minimums, letter-grade quality scoring, persona openings, enterprise comms/
  regulatory templates, 471-line SKILL.mds.

---

## 3. ansible/ansible-runner

The reference execution model (we depend on it zero percent at runtime).

**Key findings**

- Filesystem-as-interface: all inputs normalized on disk under
  `private_data_dir` before execution; same directory in → same behavior out.
- Per-run artifact dir: `command` (argv/cwd/env for replay), `stdout`,
  `stderr`, `rc`, `status` (one word), `job_events/*.json` — each event file
  `{counter}-{uuid}.json` written atomically (tmp+rename), readable by tailing.
- Terminal status decided by explicit precedence (canceled > timeout >
  rc≠0→failed, else successful); lifecycle statuses `unstarted/starting/
  running` kept distinct.
- Caller surface is tiny: status, rc, stdout, stderr, events, stats + a few
  callbacks. Backends vary (local/container) because the execution surface is
  just argv+cwd+env.

**Borrowed by CompoundOps**

- Run-record dir shape and discipline (docs/architecture.md §6): one-word
  `status` file, `commands.log`, `evidence/`, reproducible command record.
- Terminal-status precedence + enum-in-one-module (their drift between
  `success`/`successful` in docs vs code is the cautionary tale).
- "Filesystem is the interface" → everything a workflow needs or produces is a
  file under `.ops/`; runs are inspectable/testable from disk alone.
- Write interim state at start so killed runs leave a trace (they only write
  terminal state at completion — an explicitly noted gap).
- The executor Protocol stays argv/cwd/env-shaped so AnsibleRunner /
  Docker / Kubernetes executors remain additive.

**Rejected**

- pexpect + ANSI/base64 event smuggling through stdout, the callback-plugin
  merge dance, password-expect tables, streaming transmitter, container
  isolation machinery, ~60-kwarg entry point (we take a small dataclass).

---

## 4. thedotmack/claude-mem (v13.25.1)

Persistent-memory plugin for Claude Code (SQLite/FTS + optional Chroma). We
borrow concepts only — none of the stack.

**Key findings**

- Capture at natural boundaries via hooks, always async, never blocking the
  primary flow; raw events truncated with explicit markers.
- Summary-before-store: a side observer LLM compresses raw tool events into a
  fixed schema (`type` from a 9-value taxonomy, `concepts` from a 7-value
  vocabulary, facts[], files[]) with an explicit noise skip-list; provenance
  rows link every summary back to raw sources.
- Recall: passive injection at session start (newest-N, token-budgeted, full
  detail for only the top few), active FTS/vector search, and just-in-time
  per-file recall. Their "progressive retrieval" is a 4-layer cost ladder:
  index row → timeline → full observation → raw body ("the layer you skip 95%
  of the time").

**Borrowed by CompoundOps**

- Capture at natural boundaries = **run boundaries**, not per-tool-call: a
  CompoundOps "event" is a completed run record; summarization into an
  Experience happens at `learn`, gated by the capture bar.
- Summary-before-store with a fixed schema and controlled vocabularies — this
  is precisely why rule-based scoring suffices in V0.1: `task` is an enum,
  components/symptoms reuse corpus spellings.
- Provenance: `source_run` on every experience (their `memory_sources`
  pattern; git gives us the rest for free).
- Layered recall output: recall prints an index line per hit with score and
  matched signals; the agent reads full bodies only for the top hits it
  actually uses.
- Noise gate as pure rules: `learn` refuses runs with no problems/failures
  (nothing durable to learn) unless forced.
- Explicit elision markers when the recorder truncates evidence
  (`<elided N bytes>`) — never silently.

**Rejected**

- The entire stack: SQLite/FTS5, Chroma embeddings, Postgres+BullMQ, the
  always-on HTTP worker, a second LLM observer session per event, 64 KB raw
  body retention, cloud sync/web viewer. V0.1's store is YAML + Markdown +
  Git + rule scoring, per project constraint.

---

## Synthesis: how the four shape V0.1

| Concern | Source of the design |
|---|---|
| The compound loop, capture bar, dedupe, grep-first recall | compound-engineering-plugin |
| Skill authoring, negative routing, exit-code contract, self-QA gates | claude-skills |
| Run-record/artifact/status discipline; executor decoupling | ansible-runner |
| Boundary capture, fixed schema, provenance, layered retrieval, noise gate | claude-mem |
| Safety model (modes, gates, redaction) | project requirement; reinforced by all four (human approval gates before mutation appear in both ce-plugin and claude-skills doctrine) |

Convergence worth noting: three of the four independently arrive at
"summarize into a small fixed schema at natural boundaries, retrieve by cheap
structured matching first, read full text only for the shortlist." That is
exactly V0.1's experience design, which increases confidence that YAML+Git+
rule-scoring is the right minimal substrate.

Divergence we resolve deliberately: ce-plugin's capture is agent-prompted with
a human in the loop by default; claude-mem's is automatic with LLM
summarization. CompoundOps takes the ce-plugin side — deterministic extraction
from run records, human review before anything enters the trusted pool —
because production operations demand an auditable governance chain, not an
autonomous writer.
