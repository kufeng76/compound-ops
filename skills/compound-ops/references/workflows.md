# Workflow reference

Check CLI help before using the preview or demo. For preview use only
`compoundops init --detect --dry-run --json`. For the isolated POSIX demo use
`compoundops demo`. If unsupported, stop. Never run a protected test with a
CLI that lacks `test --approve`. See [approval gates](safety.md#approval-gates).

| Workflow | Command shape | Min mode | Status |
|---|---|---|---|
| inspect | `compoundops inspect --env <env>` | read | live |
| test | `compoundops test --env <env> --mode apply [--approve]` | apply | live |
| verify | `compoundops verify --env <env> [--strict]` | read | live |
| health | `compoundops health --env <env> [--strict]` | read | live |
| deploy | `compoundops deploy --env <env> [--mode plan\|apply] [--approve] [--accept-risks]` | plan | live |
| rollback | `compoundops rollback --env <env> [--mode plan\|apply] [--approve]` | plan | live |
| run | `compoundops run <task> --env <env> --mode apply [--approve]` | apply | live |
| diagnose | `compoundops diagnose --env <env> [--service <s>] [--symptom "..."]` | read | live |
| recall | `compoundops recall --task <t> --env <env> [--component c ...] [--symptom s] [--keywords k] [--include-candidates]` | read | live |
| learn | `compoundops learn [--run <id>] [--force]` | — | live |
| experience | `compoundops experience list\|verify\|deprecate\|show <id>` | — | live |
| feedback | `compoundops feedback --title <t> --body <b> [--kind bug\|suggestion] [--command <c>] [--run-id <id>]` | — | live |

**Health decisions**

Read `data.overall` for health and `data.status` plus `data.health` for verify.
Report failed checks before unknowns. SKIPPED is outside scope. Compare
`coverage.verified` with `coverage.expected`, then inspect `reason`, `evidence`,
`location` and `next_step`. A 3xx is inconclusive by default. A 200 with
no assertion only proves the expected status. Confirm what the user needs
to verify before recommending a change.

When supported, `--strict --json` gates on `data.required_ready`, including
applicable disks and, for verify, required log scans. Optional checks can
still degrade the aggregate. A gate needs a required project check beyond
the implicit disk. For all applicable checks to pass, require READY as well.
Deploy and tasks with health verification report results **after** execution.
Check `executed` before suggesting further action. Missing evidence alone
never authorizes a retry, rollback or repair.

**Diagnose division of labor** — the CLI deterministically collects evidence
(service probes, log tails, dependencies, system facts, recent deploy/test
runs, recalled experiences incl. candidates) into
`<run>/evidence/diagnose-bundle.yaml` + `diagnose-report.md`. Manifests can
extend collection: services.*.logs.command brings container logs into
diagnose/verify/deploy-failure evidence, and diagnose.facts declares extra
read-only system facts. YOU form
hypotheses from that bundle, verify each against evidence, and propose a
repair as a plan — never mutate the target directly out of diagnose. Exit
code 1 means failing signals were found (failed checks, unavailable probes
or recent failed deploy/test/rollback runs — transient faults
included). After a fix is applied and
verified, run `compoundops learn` to capture the lesson candidate.

**Feedback** — files issues about compoundops itself on the configured
tracker: GitHub Issues by default (repo `kufeng76/compound-ops`), or GitLab
when `provider: gitlab` is set in `~/.compoundops/feedback.yaml` (dedup by
exact open-issue title: a match adds a +1 comment, otherwise a new issue is
created; an environment footer is appended and known token shapes are
redacted). On failure (token expired/revoked / network / API error) the draft
is saved under `$COMPOUNDOPS_HOME/feedback/outbox/` and the command still
exits 0 — report the draft path.
Token: `$COMPOUNDOPS_GITHUB_TOKEN` (GitLab: `$COMPOUNDOPS_GITLAB_TOKEN`) or
`token:` in `~/.compoundops/feedback.yaml`; `use_gh: true` there borrows a
local `gh` login when no token is set. Until a token exists every submission
lands in the outbox.

Deploy's recall + preflight are live: verified experiences matching the task,
components, and environment surface as known risks; their `preflight_checks`
run before anything changes; a failing check from a high-severity experience
blocks APPLY unless `--accept-risks`.

Deploy also surfaces matching **candidate** (unreviewed) experiences in its
plan and human output — labeled `unverified candidate`, listed for review,
never run as preflight checks and never blocking. Point the user at
`compoundops experience show <id>` or a `diagnose` run.

`rollback` runs the manifest-declared rollback command: plan mode previews
it, APPLY executes with the same approval gate as deploy, and its output is
captured to `evidence/rollback-output.txt`. Deploy failure resolutions point
at it explicitly rather than defaulting toward a rollback.

**Custom tasks** — anything the project declares under `tasks:` (index
builds, backfills, migrations) runs through `compoundops run <name>` with
the same discipline: APPLY-only, approval-gated on protected environments,
output always captured to `evidence/<task>-output.txt`, optional
`verify: health` after success, and recalled experiences (candidates
display-only). Prefer a declared task over improvised docker/ssh commands.

Every action workflow (test/deploy/rollback/run) writes its full command output
to `evidence/<task>-output.txt` even on success — cite it instead of
`commands.log` when investigating a failure. On execute failure, every
service with a declared logs channel is also tailed into
evidence/service-<name>-logs.txt.

Every workflow writes a run record under `.ops/runs/<run-id>/` (run.yaml,
status word, commands.log, evidence/, summary.md) — cite the run id from the
JSON `run` field when reporting.

## Workflow contracts (what you must do as the agent)

- **deploy**: run plan mode first; read recall output; surface known risks and
  preflight failures to the user; obtain explicit approval for protected
  environments; then apply; then run `verify`; report the run id.
- **diagnose**: evidence before hypotheses. Run the collector in read mode,
  read the bundle, form hypotheses, propose a repair plan — do not mutate
  until the user approves and mode allows.
- **learn**: only capture lessons that pass the counterfactual bar — would the
  problem plausibly recur without this note? Extract facts from the run
  record; leave judgment fields for human review.

## Evidence requirements

Every report to the user should name: the run id, the checks that passed or
failed with their evidence file, and any experience ids that were recalled.
