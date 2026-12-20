# Contributing to CompoundOps

Thanks for your interest. CompoundOps is a small project with one maintainer,
so this guide is short and direct.

## Ways to contribute

- **Report a bug or suggest a feature** — open an issue (templates are
  provided). For anything about the tool itself you can also run
  `compoundops feedback` from inside a project.
- **Improve the documentation** — a pull request against `docs/` is always
  welcome. English is the mainline; the Chinese guides are kept in step.
- **Add a manifest template** for a deployment shape that is missing
  (`src/compoundops/manifest/templates/`).
- **Fix a bug** — issues labeled `good first issue` are the best starting
  point. [ROADMAP.md](ROADMAP.md) lists what is planned and how to vote on it.

By taking part you agree to uphold the [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

## Development setup

Python ≥ 3.10. [uv](https://docs.astral.sh/uv/) is the fastest way to start:

```bash
git clone https://github.com/kufeng76/compound-ops && cd compound-ops
uv sync --extra dev
uv run --extra dev pytest tests/ -q
```

Plain pip works just as well:

```bash
python -m venv .venv && .venv/bin/pip install -e ".[dev]" && .venv/bin/python -m pytest tests/ -q
```

The suite is hermetic: no network, no real SSH, a simulated example project.
It takes well under a minute.

## Ground rules

1. **Tests first.** Every change ships with tests, and the suite must stay
   green on Python 3.10 through 3.14. `ruff check src tests` is the lint gate:
   it parses the code as Python 3.10, so syntax that only newer interpreters
   accept fails there.
2. **The CLI is the logic; the skill is policy.** Behavior belongs in
   `src/compoundops/`, where it can be tested. `skills/compound-ops/` must stay
   a byte-identical mirror of `src/compoundops/skill/` (a test enforces it).
3. **Docs are tested.** The commands in the quickstarts and the manual are
   executed by doc-rot tests. A new command needs a
   `` ### `compoundops <command>` `` section in `docs/manual-zh.md`, and new
   flags belong in that command's flag table.
4. **Keep the boundaries.** No web UI, database, vector store, Kubernetes
   operator, CMDB or monitoring platform. CompoundOps reuses the automation a
   project already has instead of inventing new automation.
5. **Safety changes need a rationale.** Anything touching
   `src/compoundops/safety/`, `executor/classify.py` or the approval gates
   must explain the threat model in the pull request, with
   [docs/security-model.md](docs/security-model.md) updated alongside.
6. **Never commit credentials.** gitleaks runs in CI, and the suite carries a
   hygiene guard that rejects credential shapes.
7. **The repository is also a Claude Code plugin marketplace.**
   `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` must stay
   coherent: the plugin name equals the skill's name, and the plugin `version`
   equals the CLI version (tests enforce both, because a plugin's `version`
   pins users until it changes). Run `claude plugin validate
   .claude-plugin/plugin.json --strict` and `claude plugin validate . --strict`
   after touching either file.

## Pull requests

1. Fork the repository and create a branch for your change.
2. Add or update tests, then run
   `uv run --extra dev pytest tests/ -q` and `uvx ruff check src tests`. If you
   touched a file under `.github/workflows/`, also run
   `uvx --from actionlint-py actionlint -oneline .github/workflows/*.yml`.
3. Open the pull request against `main` and describe what changed and why.

CI runs the suite on Python 3.10 and 3.14, the lint gate (ruff, actionlint on
the workflow files, the plugin manifests), gitleaks over the full history and a
wheel smoke test.

## Releases (maintainers)

- Releases are tagged `vX.Y.Z`. Only new tags are added; tags are never
  rewritten.
- A release bumps the version in `pyproject.toml`,
  `src/compoundops/__init__.py`, and `.claude-plugin/plugin.json` together
  (tests enforce it) and updates the version mentioned in the quickstarts and
  the manual.
- Pushing a tag runs the `release` workflow: it builds the sdist and wheel,
  runs the same CI checks as a branch push, and tests the built wheel on
  supported Python versions, including a Windows 3.13 job. Publishing requires
  both CI and artifact verification to pass. The pypi environment controls
  trusted publishing and creation of the GitHub Release.

## Security

Please do not open public issues for vulnerabilities — see
[SECURITY.md](SECURITY.md).
