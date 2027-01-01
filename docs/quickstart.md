# Catch a repeat failure before your deploy script runs

Keep your scripts. Two services start, then a missing runtime stops the third.
A teammate reviews the evidence and adds a high-severity check. On recall,
a failed check blocks the retry by default. Zero new deploy script calls.
Repair the runtime and all three services reach READY.

## 1. Reproduce the fault

Install CumulOps in a Python 3.10+ virtual environment. The command is
compoundops. No model, key or skill required. On Windows see PowerShell below.

**Install v0.25.0**. Add `--upgrade` if you already have an older version.
Check the version before running the demo.

```bash
python -m pip install cumulops
```

```bash
COMPOUNDOPS="${COMPOUNDOPS:-compoundops}"
$COMPOUNDOPS --version
$COMPOUNDOPS --help
$COMPOUNDOPS init --help
```

**Isolated POSIX demo**. Run this anywhere. The temporary project simulates
review and cleans itself up. Look for `delta=0` on recurrence and `delta=1`
after repair. Continue at section 2 without cloning anything.

```bash
$COMPOUNDOPS demo
```

**Optional fallback for v0.22.2** needs Git, a POSIX shell and python3. Use a fresh clone
in an empty directory and a clean shell without shared experiences. The script resets sample state, logs, runs and knowledge,
and simulates human review.

```bash
git clone --depth 1 --branch v0.22.2 https://github.com/kufeng76/compound-ops.git compound-ops && cd compound-ops
```

```bash
COMPOUNDOPS_HOME="$PWD/.demo-home" sh examples/image-search/demos/run-demo-c.sh
```

Expect a failed deploy, then `EXP-0001` and `blocked as expected — exit 2`,
then `verified READY`. Candidates alone cannot block.
[Sample check and evidence](benchmarks/README.md).

### Optional three-service health check in that fresh clone only

```bash
cd examples/image-search
```

"Power on" the simulated machine (middleware reachable + CANN runtime
installed):

```bash
sh scripts/provision.sh
```

Start the simulated services. `deploy` plans by default and can run read-only checks.
`--mode apply` executes the deploy script. Here that command is the
example's own `scripts/deploy.sh`, whose whole effect is to write marker
files under `state/` and `logs/` in the bundled example. This step is for
the example only: do not run `deploy --mode apply` on your own project as
part of this walkthrough.

```bash
COMPOUNDOPS_HOME="$PWD/../../.demo-home" $COMPOUNDOPS deploy --env test --mode apply
```

Inspect the environment — what runs on this "machine" and whether the
dependencies are healthy:

```bash
$COMPOUNDOPS inspect --env test
```

Read the [health report](health.md). After the demo deploy, all three service
checks should pass. UNKNOWN needs evidence and SKIPPED is outside this environment.
Use `--strict` to gate automation on required checks. Check disk location too.

```bash
$COMPOUNDOPS health --env test
```

Every command leaves a run record under `.ops/runs/<run-id>/` (status, command
log, evidence); `summary.md` is the human-readable digest.

Browse that history — `runs list` shows runs, `runs report` summarizes the
last week (success rate, deploy timeline, failure causes, experience recalls),
`runs show <run-id>` opens one run:

```bash
$COMPOUNDOPS runs list
```

```bash
$COMPOUNDOPS runs report
```

```bash
# skip-in-doc-test: use a run id from your own `runs list` output
$COMPOUNDOPS runs show run-20261015-091525-a360
```

Run directories accumulate. Cleanup is plan-first: `runs prune --keep 100`
only lists what it would delete; add `--yes` to actually do it (running runs
are never touched):

```bash
$COMPOUNDOPS runs prune --keep 100
```

Preview a rollback — the default plan mode only shows the command it would
run:

```bash
$COMPOUNDOPS rollback --env test
```


## 2. Preview your project

Check `compoundops init --help`
for `--dry-run`. In your own directory run `compoundops init --detect --dry-run`
(optionally add `--json`). It checks filenames. Keep existing manifests and
review all placeholder commands, probes and targets. Each independent exercise
below creates and validates files only in a new scratch directory.

### Existing scripts

The scripts template maps `test.command`, `deploy.command` and `rollback.command`
to their respective `./scripts/*.sh` files. A test or deploy filename suffices
for detection. Check paths and arguments and remove missing actions.

```bash
(
  set -e
  sample=$(mktemp -d)
  cd "$sample"
  mkdir scripts
  touch scripts/test.sh scripts/deploy.sh scripts/rollback.sh
  compoundops init --template scripts --dry-run
  compoundops init --detect
  compoundops validate
)
```

### Compose

No Docker needed. A running container says little about HTTP readiness.
Check the real API health URL, route, port and response. A 502/503 is a separate
optional investigation. Replace sample Compose actions with your existing
wrappers where applicable.

```bash
(
  set -e
  sample=$(mktemp -d)
  cd "$sample"
  printf 'services: {}\n' > compose.yaml
  compoundops init --template compose --dry-run
  compoundops init --detect
  compoundops validate
)
```

**Older v0.22.2** has no preview. Read [scripts](../src/compoundops/manifest/templates/scripts.yaml)
or [compose](../src/compoundops/manifest/templates/compose.yaml).
Only if you completed the optional health check and are still in the example
directory, practice writing a manifest in a fresh copy.

```bash
cd ../.. && mkdir my-app && cd my-app &&
cp -r ../examples/image-search/scripts . &&
$COMPOUNDOPS init --detect &&
$COMPOUNDOPS validate
```

For your project, scaffold only in a copy you choose. Edit and run
`compoundops validate`. Only after reviewing targets and commands, consider
`compoundops inspect --env dev` or `compoundops deploy --env test`. Even a
default deploy plan can run read probes and write records.

## 3. Optional agent setup

The plugin supplies the `compound-ops` skill only. Install the CLI separately.
Installation replaces the target copy. Choose `compoundops skill-install --host codex`,
`compoundops skill-install --host claude` or `compoundops skill-install --host cursor`.
Claude Code installation and `skill-check` use
`$CLAUDE_CONFIG_DIR/skills` when configured, otherwise `~/.claude/skills`.
Project installs still use the project directories.
To inspect files only, use `--target DIR` with a new scratch directory.

> Preview the template, proposed and preserved files and script mappings.
> No writes, connections or project scripts. If the CLI lacks preview support,
> explain the limitation and stop.

**Install the skill** so your agent can drive the CLI in natural language —
one package serves Claude Code, Codex, Cursor and DeepSeek Harness:

```bash
# both user-level locations at once (Claude profile + ~/.agents/skills)
compoundops skill-install --host all
```

The recommended way to roll it out to a team is **through the project repo**:
run this once in the project root and commit — whoever clones gets the skill,
whatever tool they use:

```bash
# run inside your project; commit the .agents/skills and .claude/skills dirs
compoundops skill-install --project
```

**Claude Code only: install it as a plugin instead.** The same skill is
published as a plugin from this repository, so Claude Code can keep it up to
date:

```text
/plugin marketplace add kufeng76/compound-ops
/plugin install compound-ops@compound-ops
```

**DeepSeek Harness (DSH)** can read the shared `~/.agents/skills` copy from
`--host codex` or `--host all`. To manage the skill in one profile, install
the bundle instead. Use your profile name in place of `web`. The terminal
route needs `dsh` and `pnpm` on PATH.

```bash
# skip-in-doc-test
dsh plugin --profile web add github:kufeng76/compound-ops#v0.25.0
compoundops skill-check
```

On Desktop, paste `github:kufeng76/compound-ops#v0.25.0`
into **Plugins → Add plugin**. The bundle provides the skill only. Install
the CLI separately and restart the profile to load the skill. Use the Git
address including its tag, as the bare npm name belongs to another package.

Use the updated skill and CLI for previews. Older skills may scaffold or
submit feedback automatically. Use the [Two tasks · 双语试用卡](trial.md) for voluntary
manual feedback. Review targets and commands before requesting inspection.

### Upgrading

A release only ever adds a new tag. Upgrade the CLI first, then reinstall the
skill:

```bash
pip install --upgrade cumulops
```

Only for copies installed with `--host all`, run the following step.

```bash
compoundops --version && compoundops skill-install --host all
```

Project-level skill copies (the ones `--project` committed) are refreshed by
the project's maintainer, who re-runs `compoundops skill-install --project`
and commits.

Finally confirm both sides agree (`overall: ok`; the command itself always
exits 0 — drift is a hint, not an error):

```bash
$COMPOUNDOPS skill-check
```

If you installed the skill as a Claude Code plugin, Claude Code manages its
updates instead of `skill-install`: bring it to the new version with
`claude plugin update compound-ops@compound-ops`. `skill-check` inspects that
copy as well (marked `[claude code plugin]`) and, when it drifts, prints the
`claude plugin` command that fixes it — `skill-install` would only add a
duplicate copy.

For a DSH bundle, look for `[deepseek harness bundle]` and `match`.
If the files differ, review the `dsh plugin` command for that profile.
To change a pinned tag in Desktop, remove the bundle and add the new Git
address. Recheck after installation. Skip `skill-install` for managed copies.

## Deploying to a PaaS or an in-house ops platform?

When the deploy target is not an SSH host but a PaaS or a proprietary ops
platform, start from `--template platform-cli`: besides the manifest it
scaffolds four executable `scripts/paas-*.sh` wrapper skeletons (adjust the
API base URL, auth and app name). The step-by-step guide (six-question survey,
field mapping) is in Chinese for now:
[docs/platform-integration-zh.md](platform-integration-zh.md).

## Provisioning OS installs over iBMC (Huawei BMC / Redfish)?

Use `--template ibmc`: it scaffolds two executable wrappers
(`scripts/ibmc-status.sh`, read-only status, and `scripts/ibmc-install-os.sh`,
the install trigger), with lab / prod environments where prod goes through the
approval chain. Guide: [docs/ibmc-provision-zh.md](ibmc-provision-zh.md).

## Operating MySQL / PostgreSQL instances?

For status checks and backups on MySQL or PostgreSQL, start from
`--template mysql` / `--template postgres`: each scaffolds two executable
wrappers (`*-status.sh` + `*-backup.sh`), again with lab / prod environments.
Guide: [docs/db-ops-zh.md](db-ops-zh.md).

## Operating AI / model-serving stacks?

For a model web front end (containers) plus remote inference / extraction
services and a vector store, start from `--template ai-service`: curl command
health checks, a `docker logs` log channel, `docker inspect` version capture,
container / accelerator (GPU/NPU) diagnose facts, long-running build tasks
(`verify: health`) and data-disk growth rules.

## Next

- **Reference manual** (every command, exit codes, manifest fields, FAQ) —
  [docs/manual-zh.md](manual-zh.md) (Chinese)
- **Architecture** — [docs/architecture.md](architecture.md)
- **Security model** (READ / PLAN / APPLY, production approval gates,
  redaction) — [docs/security-model.md](security-model.md)
- **Operational memory** (the experience loop) —
  [docs/experience-loop.md](experience-loop.md)
- **中文文档**：[十分钟上手](quickstart-zh.md) · [使用与操作手册](manual-zh.md) ·
  [团队推广 checklist](adoption-checklist-zh.md) · [标杆案例模板](benchmark-case-template-zh.md)

## Windows PowerShell

With the CLI installed, open an empty directory in Windows PowerShell 5.1
and run the following local check. The image-search demo above uses Bash.

```powershell
compoundops init --template empty
compoundops validate
compoundops inspect --env dev --json
```

Check OS, disk and memory in the output. The default template also probes
sample services that may be absent. An inspect exit of 0 means collection
finished. If all three system facts are unavailable, inspect exits 1.
For Linux over SSH keep the default POSIX target, use OpenSSH keys
and specify Linux paths. For a Windows SSH target set `platform: windows`
on the environment or host role. See [target selection](architecture.md#windows-targets).
