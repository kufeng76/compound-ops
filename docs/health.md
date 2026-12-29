# Reading a health report

Run `compoundops health --env lab` to see the checks for one environment.
The run saves the same summary in `evidence/health.txt` without the local
run directory. Review project names, roles and configured paths before sharing.
Use `--json` or `evidence/health.json` for automation. The report covers only declared items and the
disk rule. An omitted service leaves no row. Declare it with `backup: {}`
to make the gap visible. See the [sample manifest](../examples/health.yaml)
and [Chinese manual](manual-zh.md).

A service can respond while work is failing. A port check proves a connection,
a process check finds a matching process and a plain HTTP check reports an
expected status. Use a dedicated readiness endpoint to test readiness. For a
business condition such as a recent successful backup, point a reviewed
read-only command at the actual record and have it return zero only on success.

## How to decide

Each run starts fresh. A previous pass cannot fill a gap. The first matching
row determines `data.overall`.

| Result | Evidence | Next action |
|---|---|---|
| FAILED | A required service check failed. | Investigate that check first. |
| DEGRADED | A dependency or optional service failed, or a disk reached its warning threshold. | Review the affected component. Look for unknown items too. |
| UNKNOWN | Evidence is missing or inconclusive, or no required project check applies beyond the implicit disk. | Check scope and collection, then supply the missing evidence. |
| READY | Every applicable check passed and at least one required check applies beyond the implicit disk. | Confirm that the checks cover the operation you intend to perform. |

A service reports READY, FAILED, UNKNOWN or SKIPPED. Its `checks[0]`, a
dependency's `check` and each `resources.disk_paths[]` use PASS, FAIL,
WARN (disk threshold), UNKNOWN or SKIPPED. SKIPPED means out of scope,
including a missing role in a declared host table. It never counts against
coverage or the gate. Missing configuration within scope is UNKNOWN.

## Evidence and coverage

- `location` identifies the probe target as `local`, `ssh:primary` or
  `ssh:<role>`. For an unattempted check it indicates routing only. The
  service's `host` is its declared role. Without a roles table the primary
  executes the check. Dependencies and disks always use the primary.
  The default disk is the working directory at 85%, the project directory
  for local execution. It tells you nothing about another machine.
- `attempted` means submitted to the executor. `collected` means an
  observation was obtained. `evidence` identifies its scope (for example
  `http_status`, `http_content`, `connection`, `command_exit`, `process`,
  `port`, `disk_usage`) or is null. Read `http_status`, `reason` and
  `next_step` instead of parsing display text. Reasons include
  `not_configured`, `transport`, `timeout`, `command_missing`,
  `execution_error`, `invalid_response`, `redirect` and `disk_unavailable`.
- `collection` is complete when every applicable item has an observation,
  partial when only some do, and unavailable when none do. A 302 can
  complete collection while leaving readiness unknown. A 503 is a
  collected, verified negative result.
- `coverage.expected` counts applicable services, dependencies and disks.
  `verified = passed + abnormal`, `expected = verified + unknown`.
  `attempted` and `skipped` are separate counts. `percent` is verified
  divided by expected, as a percentage rounded to one decimal, or null
  for an empty scope. Even 100% verification can mean UNKNOWN if
  only optional checks and the implicit disk apply. A disk threshold outside
  1–100 yields UNKNOWN (`invalid_threshold`) even when usage was measured.

## HTTP policy

The built-in HTTP probe sends one GET from the selected target and never
follows redirects. By default 2xx passes, 3xx is UNKNOWN and other valid
codes fail. An explicit `expected_status: [200, 204]` replaces that rule.
Accepting 302 proves only the expected response. An optional `contains`
adds a case-sensitive literal match on small UTF-8 responses (64 KiB limit).
A mismatch fails even on 200. Missing, oversized or invalid probe output
is UNKNOWN. Use a reviewed command for a typed JSON assertion or a more
complex condition. Never put credentials in the URL.

Service `health.timeout` accepts 1–300 seconds. Defaults are 5 seconds
for HTTP and 60 for other service probes. The default outer timeout stays
at 60 seconds to accommodate SSH and PowerShell startup. Setting an explicit
HTTP timeout allows 5 additional seconds for executor overhead. Dependency and disk commands have 30
seconds. Existing SSH read retries still apply. Custom checks define
their own success criteria. Missing executables (127 or 9009), inability
to execute (126), executor errors and timeouts are inconclusive. Other
ordinary nonzero command exits mean the check failed.

## Automation and migration from 0.23.1

- The outer `ok` and run `status` describe the command's exit policy.
  Inspect `data.overall` for health, `data.status` and `data.health` for
  verify. Verify also reports log findings, including unreadable channels,
  as DEGRADED unless already FAILED. Health coverage excludes log scans.
- Default exit 1 still covers required service failures and inability to
  run a required service check. Malformed or empty HTTP output now fails
  this gate. Missing declarations and default 3xx alone exit 0, as do
  dependency and disk issues alone. Codes 2 and 3 keep their existing
  policy and configuration meanings.
- Use `compoundops health --env lab --strict --json` before a change
  when current readiness is a prerequisite. Use `verify --strict` after
  a change. Both exit 1 unless `data.required_ready` is true. This needs
  a required project check in scope and every required check passing,
  including applicable disks. Verify also requires clean log scans for
  required services. Services and dependencies default to `required: true`.
  Mark an item `required: false` to keep it visible without blocking.
  To require optional checks too, require READY in the corresponding
  aggregate. Treat missing fields on older versions as unverified.
- Deploy's dependency review remains advisory. Deploy and tasks with
  `verify: health` use the default gate **after** the command ran.
  Inspect `data.health` and `executed` before taking further action.
  No automatic rollback follows. Rollback reports script execution only.
  Inspect and diagnose collect evidence. A clean exit cannot certify health.
- Old manifests need no new fields. Audit redirect-dependent endpoints,
  empty probes, malformed URLs and scripts that assume every declared item
  passed. Use HTTP(S) URLs without embedded credentials, valid ports and
  nonblank commands. Use portable variable names and filename-safe service
  and diagnostic fact names. Quote names such as `'on'` that YAML would
  otherwise parse as a boolean. The report
  keeps `command` as null and `disk_raw` as an empty string. Consumers
  should use the structured evidence fields. Log command arguments are
  withheld in verify and diagnose labels and deploy failure evidence.
  These workflows can still capture sensitive log output. Review it before
  sharing. No previous runs are rewritten.
