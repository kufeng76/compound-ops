#!/bin/sh
# Unit + integration tests (safe to run before deploy).
set -e
cd "$(dirname "$0")/.."

echo "== unit =="
[ -f VERSION ] && echo "ok 1 - version file present"
[ -x scripts/deploy.sh ] && echo "ok 2 - deploy automation executable"
[ -x scripts/rollback.sh ] && echo "ok 3 - rollback automation executable"

echo "== integration (middleware reachable) =="
for d in mysql redis kafka; do
  if ./scripts/dep-$d.sh >/dev/null 2>&1; then
    echo "ok - $d reachable"
  else
    echo "not ok - $d unreachable (run scripts/provision.sh first)"
    exit 1
  fi
done

echo "ALL TESTS PASSED"
