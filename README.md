# CompoundOps

[![CI](https://github.com/kufeng76/compound-ops/actions/workflows/ci.yml/badge.svg)](https://github.com/kufeng76/compound-ops/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/cumulops)](https://pypi.org/project/CumulOps/)
[![Python](https://img.shields.io/pypi/pyversions/cumulops)](https://pypi.org/project/CumulOps/)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](https://github.com/kufeng76/compound-ops/blob/main/LICENSE)

**Turn a deployment failure into a check that catches it next time.**

Keep your shell scripts or Compose workflow. CompoundOps records a failed deploy
and lets a teammate review a preflight check. When a **verified** lesson matches
and its **high-severity check fails**, the CLI blocks the retry by default.
A candidate alone cannot run checks. Use the CLI alone or with Codex, Claude Code, Cursor or DeepSeek Harness.

[中文快速入门](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart-zh.md) ·
[English quickstart](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart.md) ·
[How the check works](https://github.com/kufeng76/compound-ops/blob/main/docs/experience-loop.md)

| Simulated incident | What happens |
| --- | --- |
| First attempt | API and frontend start. Vector search fails on a missing runtime. |
| Same fault after review | `EXP-0001` fails preflight. Exit 2, **0 new deploy script calls**. |
| After repair | The deploy script runs once and all three services verify `READY`. |

![Terminal showing a partial deployment, a blocked retry and recovery](https://raw.githubusercontent.com/kufeng76/compound-ops/main/docs/assets/demo-c.gif)

## Try a repeat failure locally

In a fresh Python 3.10+ virtual environment, install **CumulOps** from PyPI.
The command is **compoundops**. No model, API key or skill required.

```sh
python -m pip install cumulops
compoundops --version
compoundops --help
compoundops init --help
```

**On POSIX**, run the installed demo from any directory. It simulates human
review in a disposable project and counts actual script calls. Look for
`delta=0` on the blocked retry and `delta=1` after repair. No Git or uv required.
Windows users can follow the [PowerShell walkthrough](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart.md).

```sh
compoundops demo
```

**Optional fallback for v0.22.2** · Use Git, [uv](https://docs.astral.sh/uv/) and a POSIX shell
in an empty directory. Use a fresh clone every time. The
[Demo C script](https://github.com/kufeng76/compound-ops/blob/main/examples/image-search/demos/run-demo-c.sh)
resets the example's state, logs, runs and knowledge. It simulates human review.
Use a clean shell without shared experience libraries. Keep organization policies in force.

```sh
git clone --depth 1 --branch v0.22.2 https://github.com/kufeng76/compound-ops.git compound-ops-demo &&
COMPOUNDOPS_HOME="$PWD/compound-ops-demo/.demo-home" COMPOUNDOPS= uv run --directory compound-ops-demo --isolated --locked sh examples/image-search/demos/run-demo-c.sh
```

Look for `deploy command failed (exit=1)`, `blocked as expected — exit 2`
and finally `verified READY`. The original script logs each invocation in
`examples/image-search/logs/deploy.log` and does not print a per-attempt counter.

## Preview your project

From your project root, preview
file changes without reading your manifest, executing scripts or writing files.

```sh
compoundops init --detect --dry-run
compoundops init --template compose --dry-run --json
```

Check the template commands against your own paths. Keep existing files.
[Try both shapes in scratch directories](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart.md).

On v0.22.2, inspect [scripts](https://github.com/kufeng76/compound-ops/blob/main/src/compoundops/manifest/templates/scripts.yaml)
or [Compose](https://github.com/kufeng76/compound-ops/blob/main/src/compoundops/manifest/templates/compose.yaml)
first. `init --detect` **writes files**. Try it only in a disposable copy.
Review targets and commands before any workflow. Even a deploy plan can run
read probes and write a local record.

**Which repeat fault would you catch before the next deploy? Where did you get stuck?**
Reply manually in [issue #1](https://github.com/kufeng76/compound-ops/issues/1)
([adoption](https://github.com/kufeng76/compound-ops/labels/adoption)) about **any project**.
One sentence is enough. The Compose 502/503 exercise is optional.
Leave out logs, configuration, hostnames and credentials.

**[Two tasks · 双语试用卡](https://github.com/kufeng76/compound-ops/blob/main/docs/trial.md)**

1. Which evidence explains the blocked retry? 哪条证据说明部署为何被拦截？
2. In the preview, which files would change? 仅预览时，哪些文件会变化？

## Upgrading from 0.22.x

Run `python -m pip install --upgrade cumulops`, update the skill through its
original installation channel, then run `compoundops skill-check`.

- Protected tests now require `compoundops test --approve` and a matching
  single-use terminal approval. Setting `two_person_approval: true` protects
  the environment and requires two distinct named reviewers.
- Review existing preflight commands against the stricter [READ rules](https://github.com/kufeng76/compound-ops/blob/main/docs/security-model.md).
  Check the target and script contents before approving. Anonymous approvals
  are rejected. Even `init --force` refuses linked manifests.

## Optional agent integration

The **compound-ops** skill guides the agent. Install only for the hosts you use.
See the [quickstart](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart.md) for setup and upgrades.

### Claude Code: install it as a plugin

In Claude Code the skill can also be installed as a plugin and kept up to date
from this repository. The plugin ships the skill only, so install the CLI
first (`pip install cumulops`), then run:

```text
/plugin marketplace add kufeng76/compound-ops
/plugin install compound-ops@compound-ops
```

After that `/compound-ops` runs the skill, and Claude picks it up on its own
whenever a task calls for it. Codex and Cursor users keep
`compoundops skill-install --host all`. Any agent that reads the Agent Skills
format can also take the skill straight from this repository with
`npx skills add kufeng76/compound-ops`; the CLI is still required, because the
skill only tells the agent how to drive it.

### DeepSeek Harness

Install the CLI separately. Add the skill bundle to the profile you use
(replace `web` as needed). The terminal command requires `dsh` and `pnpm`.

```bash
python -m pip install --upgrade cumulops
dsh plugin --profile web add github:kufeng76/compound-ops#v0.25.0
compoundops skill-check
```

In Desktop, paste `github:kufeng76/compound-ops#v0.25.0`
into **Plugins → Add plugin**. Look for `[deepseek harness bundle]` and
`match` in the check output. For upgrades, follow the profile-specific
command from `skill-check`. The bundle contains only the skill.

## The loop

```
Task → Recall → Inspect → Preflight → Plan → (approve) → Execute → Verify →
Record → Learn → human review → Verified experience → next task's recall
```

Every real task run through CompoundOps should make the next similar task
safer or faster. That loop — not feature count — is the product.

## What you get

**Eight workflows**, one command each. Every one leaves a run record with its
commands, output and evidence under `.ops/runs/<run-id>/`.

| Command | What it does |
|---|---|
| `inspect` | OS, CPU, memory, disk, runtime, dependencies, services, ports |
| `health` | [Health report](https://github.com/kufeng76/compound-ops/blob/main/docs/health.md) with coverage, unknowns, next steps and an optional `--strict` gate |
| `verify` | Post-change checks: probes, dependencies, critical logs |
| `test` | Runs the project's own test command and records the result |
| `deploy` | Plan by default: recall → preflight → plan → approval → execute → verify |
| `rollback` | Plan-first, approval-gated rollback through your own script |
| `run` | Project-specific tasks (index builds, backfills) with the same gates |
| `diagnose` | Read-only evidence bundle for the agent to reason over |

**Safety in code, not in the prompt.** The CLI enforces three modes — `read`,
`plan`, `apply` — with a command classifier, redaction of secrets in every
record, and approval gates on protected environments: a protected apply also
needs a human-recorded approval bound to the plan's digest. `deploy` defaults
to plan mode, so a bare command can never change production.

**Operational memory.** A fix is captured with `learn` as a *candidate*
experience (Markdown with YAML frontmatter, reviewed in git). A human promotes
it with `experience verify`. From then on it is recalled before similar work,
and if it carries a machine-runnable `preflight_checks` entry, that check runs
when recalled. A failing high-severity check blocks apply by default. An org
library lets one project's verified lessons protect another. Details:
[docs/experience-loop.md](https://github.com/kufeng76/compound-ops/blob/main/docs/experience-loop.md).

**Host-agnostic.** The logic lives in the `compoundops` CLI; the skill is a
thin policy layer in the open Agent Skills format, so Claude Code, Codex,
Cursor and DeepSeek Harness all drive the same core.

## What it is not

No web UI, no database, no vector store, no Kubernetes operator, no CMDB, no
monitoring platform — and it never replaces your test / deploy / rollback
scripts. CompoundOps wraps the automation you already have.

## Proof from real projects

Two real projects and one lab environment have run on it since October 2026.
The numbers are small, and reported as they are.

| Shape | Measured |
|---|---|
| A service deployed by shell scripts over SSH | 59 recorded runs, 85% success; 12 deploys, 92% success. One 30-day window: 21 runs, 95%. Preflight has blocked one high-severity deploy so far. Onboarding took about half a day. |
| A docker-compose data pipeline (lab, synthetic data) | After a fault was injected, one `compoundops diagnose --service s3 --json` located the failing sample service — previously ten-odd minutes of digging through containers by hand. |
| A systemd-managed platform with a MySQL component | Backups run as recorded tasks: 13 of 13 tables dumped, and the password appears 0 times in run records and evidence. Two real defects reported through `compoundops feedback` were each fixed within one release. |

The largest measured gain is evidence: later diagnoses carried complete
container-side output and no longer needed a login on the target machine.
[Case studies and evidence](https://github.com/kufeng76/compound-ops/tree/main/docs/benchmarks/).

## Status

Windows operators can manage Linux over SSH and run local PowerShell projects.
For Windows SSH targets, set `platform: windows` on the environment or host role.
See [Windows setup and limitations](https://github.com/kufeng76/compound-ops/blob/main/docs/architecture.md#windows-targets).

Version 0.25.x, maintained by one person, with no independent usage confirmed yet.
The projects above are maintained by the author. Issues
get a first reply within about 48 hours; there is no SLA.
[ROADMAP.md](https://github.com/kufeng76/compound-ops/blob/main/ROADMAP.md) lists what is planned and how to vote on it;
[CONTRIBUTING.md](https://github.com/kufeng76/compound-ops/blob/main/CONTRIBUTING.md) says how to pitch in.

## Documentation

- [Ten-minute quickstart](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart.md) — repeat a failure and review your setup
- [Architecture](https://github.com/kufeng76/compound-ops/blob/main/docs/architecture.md) — layering, module map, run records
- [Security model](https://github.com/kufeng76/compound-ops/blob/main/docs/security-model.md) — modes, approval gates, redaction
- [Experience loop](https://github.com/kufeng76/compound-ops/blob/main/docs/experience-loop.md) — the operational-memory design
- [中文文档](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart-zh.md)：[十分钟上手](https://github.com/kufeng76/compound-ops/blob/main/docs/quickstart-zh.md) ·
  [使用与操作手册](https://github.com/kufeng76/compound-ops/blob/main/docs/manual-zh.md) · [团队推广 checklist](https://github.com/kufeng76/compound-ops/blob/main/docs/adoption-checklist-zh.md) ·
  [标杆案例](https://github.com/kufeng76/compound-ops/blob/main/docs/benchmark-case-template-zh.md)

Manifest templates for common shapes ship with the CLI: `compose`, `scripts`,
`web-service`, `platform-cli` (PaaS or in-house ops platforms), `ibmc` (OS
provisioning over Huawei BMC), `mysql`, `postgres` and `ai-service` — see
`compoundops init --help`.

## Feedback

For trials use the manual link above. For tool bugs, `compoundops feedback`
can **post immediately** to the configured tracker with a token. Review
the destination and content first. The current skill asks permission before
sending. Older copies may submit automatically.

The CLI includes your text, CLI and Python versions, OS, project directory name,
timestamp and any supplied command or run ID. Exact open-title matches get a
comment. Known secrets are redacted on a best-effort basis. Missing credentials
or a failed submission normally leave a draft under
`~/.compoundops/feedback/outbox/` with exit 0. Check the reported outcome.

Feedback files GitHub issues by default (`kufeng76/compound-ops`) and needs a
token with Issues read/write on that repo: `export
COMPOUNDOPS_GITHUB_TOKEN=<token>`, or put `token:` in
`~/.compoundops/feedback.yaml`. Logged into the GitHub CLI? One line opts into
borrowing that login instead: `use_gh: true`. GitLab trackers stay supported
via `provider: gitlab`.

Found a security problem? Please report it privately — see
[SECURITY.md](https://github.com/kufeng76/compound-ops/blob/main/SECURITY.md).

## Principles

1. Agent decides, tools execute.
2. Evidence before diagnosis.
3. Recall before important operations.
4. Verify after every change.
5. Production changes require explicit approval.
6. One incident should make the next similar operation safer.
7. Prefer existing project automation over inventing new automation.
8. Small and embeddable: a manifest, a CLI, a skill — never a platform.

Check [good first issue](https://github.com/kufeng76/compound-ops/labels/good%20first%20issue) for small tasks when available.
Development setup, test expectations and the pull-request flow are in
[CONTRIBUTING.md](https://github.com/kufeng76/compound-ops/blob/main/CONTRIBUTING.md).

## Repository layout

- `src/compoundops/` — the Python core and the `compoundops` CLI
- `src/compoundops/skill/` — the agent skill (`skills/` mirrors it for this repo)
- `src/compoundops/manifest/templates/` — the `init --template` manifests
- `examples/image-search/` — a simulated project; `sh demos/run-all.sh`
- `docs/` — design documents (English) and the Chinese guides
- `package.json`, `.dsh-plugin/` and `locale/` — DeepSeek Harness bundle and plugin details
- `.claude-plugin/` — the Claude Code plugin and marketplace manifests (the repository is its own marketplace)
- `tests/` — the test suite: `uv sync --extra dev && uv run --extra dev pytest`

## License

Apache-2.0 — see [LICENSE](https://github.com/kufeng76/compound-ops/blob/main/LICENSE).
