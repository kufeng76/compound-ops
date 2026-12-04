# Security policy

## Supported versions

CompoundOps is released from tagged versions. Security fixes go into the next
patch release; only the latest release receives fixes.

| Version | Supported |
|---|---|
| latest release | yes |
| older releases | no — please upgrade |

## Reporting a vulnerability

Please **do not open a public issue** for a security problem.

Use GitHub's private vulnerability reporting instead: choose
**Security → Report a vulnerability** on the repository, or open
<https://github.com/kufeng76/compound-ops/security/advisories/new>. You will
get an acknowledgement within three days, and a fix or a mitigation plan
afterwards. Coordinated disclosure is welcome; reporters are credited in the
release notes unless they prefer otherwise.

What counts, in particular:

- a way around the READ / PLAN / APPLY command classifier, the
  protected-environment approval gates, or the redaction of secrets;
- anything that lets a crafted manifest, log line or remote host run
  unintended commands on the operator's machine;
- credential leakage through run records or the feedback outbox.

## Notes for reviewers

The security model — modes, command classification, the approval chain,
redaction and their documented limits — is described in
[docs/security-model.md](docs/security-model.md). Start with its "documented,
not hidden" section: a few residual risks are accepted by design, and a report
that only restates them will be closed as `wontfix`.

CompoundOps runs commands on your behalf by definition: pointing it at an
untrusted project's manifest, or at a host an attacker controls, is outside
what it can defend against. Treat `.ops/project-ops.yaml` as code and
`.ops/runs/` as sensitive material.

## Safe harbor

Good-faith security research on your own installations is welcome.
