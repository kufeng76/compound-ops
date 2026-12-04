#!/bin/sh
# Demo A — deploy the current version to the test environment.
# Loop shown: test -> deploy PLAN -> deploy APPLY -> health -> verify ->
# run record; plus the production approval gate (blocked without --approve).
set -e
cd "$(dirname "$0")/.."
. demos/lib.sh

step() { printf '\n=== %s ===\n' "$1"; }
cops() { $COPS "$@"; }
run()  { printf '\$ compoundops %s\n' "$*"; cops "$@"; }

step "0. fresh machine + provisioning"
./scripts/reset.sh
./scripts/provision.sh

step "1. pre-deploy tests"
run test --env test --mode apply

step "2. deployment plan (default mode is plan — nothing executes)"
run deploy --env test

step "3. execute deployment on test"
run deploy --env test --mode apply

step "4. health check"
run health --env test

step "5. verification (health + critical-log scan)"
run verify --env test

step "6. production gate: prod APPLY without --approve"
run deploy --env prod --mode apply && echo "UNEXPECTED: prod should be gated" || \
  echo "(blocked as designed — production APPLY needs explicit --approve)"

printf '\nDemo A complete. Run records: examples/image-search/.ops/runs/\n'
