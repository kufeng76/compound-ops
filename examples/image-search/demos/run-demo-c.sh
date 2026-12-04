#!/bin/sh
# Demo C — THE CompoundOps demo: one incident makes the next deploy safer.
# Loop shown: CANN-less deploy fails -> diagnose (evidence) -> fix -> verify
# -> learn (candidate) -> human review (enrich + verify) -> the SAME incident
# recurs -> next deploy is BLOCKED pre-execution by the experience's
# preflight check -> fix -> deploy succeeds.
set -e
cd "$(dirname "$0")/.."
. demos/lib.sh

step() { printf '\n=== %s ===\n' "$1"; }
cops() { $COPS "$@"; }
run() { printf '\$ compoundops %s\n' "$*"; cops "$@"; }
expect_fail() {
  printf '\$ compoundops %s\n' "$*"
  if cops "$@"; then echo "UNEXPECTED: expected failure"; return 1; fi
  echo "(failed as expected)"
}
expect_blocked() {
  printf '\$ compoundops %s\n' "$*"
  rc=0; out=$(cops "$@" 2>&1) || rc=$?
  echo "$out"
  [ "$rc" -eq 2 ] && echo "(blocked as expected — exit 2)" || { echo "UNEXPECTED rc=$rc"; return 1; }
  case "$out" in *EXP-*) ;; *) echo "block did not name the experience"; return 1;; esac
}

step "0. compute node with middleware up — CANN runtime NOT installed"
./scripts/reset.sh
./scripts/provision-deps.sh

step "1. deploy anyway -> vector-search fails (partial deploy: api+frontend up)"
expect_fail deploy --env test --mode apply

step "2. diagnose from evidence"
expect_fail diagnose --env test --service vector-search --symptom "vector-search service start failed"
LATEST=$(ls -t .ops/runs | head -1)
DIAG_RUN=$LATEST   # learn from the diagnose run (symptoms + failing signals live there)
echo "--- evidence excerpt ---"
grep -m2 -E "libascendcl|CANN" ".ops/runs/$LATEST/evidence/diagnose-report.md" || true

step "3. fix the environment, redeploy, verify"
./scripts/restore-cann.sh
run deploy --env test --mode apply
run health --env test

step "4. capture the lesson from the diagnose run, then HUMAN review"
run learn --run "$DIAG_RUN"
python3 - <<'PY'
from pathlib import Path
p = Path('.ops/knowledge/experiences/EXP-0001.md')
t = p.read_text()
t = t.replace('root_cause: (to be filled during human review)',
              'root_cause: CANN runtime environment missing on the compute node '
              '(libascendcl.so not on LD_LIBRARY_PATH)')
t = t.replace('severity: medium', 'severity: high')
t = t.replace('preflight_checks: []',
              'preflight_checks:\n'
              '- check: test -f state/cann-env\n'
              '  note: CANN runtime environment must be present before deploy')
p.write_text(t)
print('review enrichment: severity -> high, machine-runnable preflight check added')
PY
# In real use a HUMAN runs this next command; the demo plays the reviewer:
run experience verify EXP-0001

step "5. history repeats: CANN breaks again before the next deploy"
rm -f state/cann-env
echo "CANN runtime environment lost"

step "6. next deploy is BLOCKED before execution by EXP-0001's preflight check"
expect_blocked deploy --env test --mode apply

step "7. fix again -> deploy succeeds (the incident made this operation safer)"
./scripts/restore-cann.sh
run deploy --env test --mode apply

printf '\nDemo C complete: the incident became a verified experience, the\n'
printf 'experience became a preflight check, and the check blocked a repeat\n'
printf 'outage BEFORE anything was executed.\n'
