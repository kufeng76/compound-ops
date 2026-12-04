# CompoundOps V0.1 — Demo Validation Report

Date: 2026-09-19 · Repo state: after Phase 5 commit · Tests: 193 passed
(`.venv/bin/python -m pytest tests/ -q`)

This report validates V0.1 against the five success criteria from the project
charter, using the simulated image-search stack in
[examples/image-search](../examples/image-search) run by
`sh demos/run-all.sh` (exit 0, 12 run records). The simulation has the same
shape as the real system — api / vector-search (Ascend-CANN dependent) /
nginx frontend / mysql-redis-kafka / a `prod` environment — so the loop is
exercised exactly as it would be against the real project, minus real hosts.

## Criterion 1 — read a manifest describing a real project

`examples/image-search/.ops/project-ops.yaml` declares 3 environments
(incl. protected `prod`), 3 services with health specs + log paths, 3
middleware dependencies with checks, and the project's existing
test/deploy/rollback scripts. Nothing about this project exists in core —
the manifest is the entire contract, validated by schema (18 validation
tests). `compoundops inspect --env test` reports facts, dependency state and
per-service probes from the manifest alone.

## Criterion 2 — real test / deploy / health workflows

Demo A (`demos/run-demo-a.sh`) runs, in order:

```
compoundops test --env test --mode apply     -> ALL TESTS PASSED
compoundops deploy --env test                -> plan generated, nothing executed
compoundops deploy --env test --mode apply   -> executed, verified READY
compoundops health --env test                -> READY (3 services, evidence)
compoundops verify --env test                -> READY (health + critical logs)
compoundops deploy --env prod --mode apply   -> BLOCKED (exit 2): needs --approve
```

Every step wrote a run record (status word, run.yaml, commands.log,
evidence/, summary.md); the deploy record contains the full step chain
recall → inspect → preflight → plan → approval → execute → verify.

## Criterion 3 — diagnose a controlled fault

Demo B fabricates a fault (vector-search stopped + `cannot bind port 8443:
address already in use` in its log) and runs
`compoundops diagnose --env test --service vector-search --symptom "..."`.
The evidence bundle (`diagnose-bundle.yaml` + `diagnose-report.md`) contains
the failing health probe, the port-conflict log tail, dependency state,
system facts, and the recent deploy run — exit code 1 signals failing
signals found. Hypothesis formation stayed with the agent (report ends in a
hypothesis workspace); the CLI never auto-fixed.

## Criterion 4 — an incident becomes a Verified Experience

Demo C, steps 1–4: a CANN-less deploy fails at vector-search
(`libascendcl.so not found`); `diagnose` captures the evidence;
`compoundops learn --run <diagnose-run>` writes candidate EXP-0001 with
symptoms, inferred components (vector-search), environment, and
`source_run` provenance; review enriches it (root cause, severity high, a
machine-runnable `preflight_checks` entry) and a **human** runs
`compoundops experience verify EXP-0001`. Governance held: the agent cannot
self-verify (store + skill policy), and only verified experiences enter the
default recall pool.

## Criterion 5 — the next similar task recalls and uses the experience

Demo C, steps 5–7 — the decisive sequence:

```
rm state/cann-env                                  # the same incident recurs
compoundops deploy --env test --mode apply
  -> blocked by failing high-severity preflight check(s) from recalled
     experience — EXP-0001: CANN runtime environment must be present ...
     (exit 2, deploy NOT executed, risk named before any change)
./scripts/restore-cann.sh
compoundops deploy --env test --mode apply
  -> deployed, verified READY
```

The recall scoring surfaced EXP-0001 (task=deploy +3, component
vector-search +3, environment test +2), its preflight check ran before
execution, and the failure blocked APPLY (overridable only by an explicit
`--accept-risks`). **One incident measurably made the next similar operation
safer — mechanically, not aspirationally.**

## Engineering quality

- 193 tests: manifest validation, executor contract, redaction, safety-mode
  gates, READ-mode command classification, health aggregation, recall
  ranking, experience lifecycle, learn gates, deploy injection, CLI
  integration, and the three demos (run as tests from a fresh checkout).
- All mutating tests run against local temp projects or the simulated stack;
  no test touches any real environment; `prod` gating is itself tested.
- Type hints throughout; PyYAML the only runtime dependency; host-agnostic
  core (Claude Code is a thin skill over the CLI contract).

## Deliberately NOT built (per V0.1 boundary)

Web UI, microservices, DB/vector store, GraphRAG, multi-agent orchestration,
Kubernetes operator, CMDB, monitoring platform, custom SSH/config management.

## Next-step decision input

V0.1 proves the loop end-to-end on a faithful simulation. The remaining step
to production value is running the same six workflows against the **real**
image-search project, which requires only a manifest (see
[examples/image-search/README.md](../examples/image-search/README.md)
"Mapping to the real project"): ssh environments + host roles, real
test/deploy/rollback scripts, real health commands. Expected frictions,
documented in docs/architecture.md §11: preflight-command portability across
macOS/Linux, multi-node host-role coverage (schema ready, workflows
currently resolve one host per run), and recall precision as the experience
corpus grows (corpus-first vocabulary mitigates).

**Recommendation:** proceed to a bounded real-project pilot (one service,
one test environment, one real incident captured end-to-end) before
deciding on company-wide investment.
